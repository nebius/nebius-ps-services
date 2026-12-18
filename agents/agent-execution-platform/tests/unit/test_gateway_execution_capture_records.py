"""Independent wire fixtures; no process capture or authority is exercised."""

import json
from copy import deepcopy
from dataclasses import FrozenInstanceError
from hashlib import sha256

import pytest

from ai_support.model_gateway.execution_capture_records import (
    ExecutionCaptureError,
    check_execution_capture_correspondence,
    decode_execution_capture,
    decode_execution_challenge,
)


def wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def profile():
    return dict(
        format="aep.gateway-cpython-process.v1",
        platform="linux/amd64",
        implementation="cpython",
        cache_tag="cpython-312",
        soabi="cpython-312-x86_64-linux-gnu",
        startup_mode="isolated_no_site",
        integrity_scope="trusted_cpython_declared_closure",
        image_identity_mode="direct_oci_manifest",
        gateway_artifact_id="image:aep-backend",
        gateway_manifest_sha256="1" * 64,
        application_wheel_sha256="2" * 64,
        runtime_lock_sha256="3" * 64,
        collector_member_sha256="4" * 64,
        expected_closure_sha256="5" * 64,
        trusted_base_sha256="6" * 64,
        runner_manifest_sha256="7" * 64,
        compatibility_profile_sha256="8" * 64,
        python_version="3.12.12",
        native_symbols=[],
        runner_artifact_id="runner",
    )


def challenge():
    return dict(
        schema_version=1,
        kind="gateway_execution_challenge",
        challenge_id="challenge",
        operation_id="operation",
        nonce="0" * 64,
        deployment_id="deployment",
        environment_id="environment",
        registration_id="registration",
        registration_revision=1,
        designation_revision=1,
        boot_id="boot",
        boot_epoch=1,
        recovery_generation=0,
        fence_revision=1,
        process_profile_sha256=sha256(wire(profile())).hexdigest(),
        issued_at="2000-02-29T12:00:00.000000Z",
        expires_at="2000-02-29T12:00:30.000000Z",
    )


def capture():
    return dict(
        schema_version=1,
        kind="gateway_execution_process_capture",
        challenge_sha256=sha256(wire(challenge())).hexdigest(),
        process_profile_sha256=challenge()["process_profile_sha256"],
        process=dict(
            pid=123,
            start_ticks="123456",
            host_boot_id="12345678-1234-1234-1234-123456789abc",
            namespaces=[
                dict(name=name, device="0", inode=str(i + 1))
                for i, name in enumerate(("cgroup", "ipc", "mnt", "net", "pid", "user", "uts"))
            ],
            cgroup_memberships=[dict(hierarchy_id=0, controllers=[], path="/fixture")],
        ),
        python=dict(
            implementation="cpython",
            version="3.12.12",
            cache_tag="cpython-312",
            soabi="cpython-312-x86_64-linux-gnu",
            isolated=True,
            no_site=True,
        ),
        started_at="2000-02-29T12:00:01.000000Z",
        finished_at="2000-02-29T12:00:02.000000Z",
        elapsed_ns="250",
        authority_granted=False,
        runtime_qualified=False,
    )


def signed(value):
    content = {key: item for key, item in value.items() if key != "capture_sha256"}
    return wire({**content, "capture_sha256": sha256(wire(content)).hexdigest()})


def refusal(function, raw, suffix="record_input"):
    with pytest.raises(ExecutionCaptureError) as caught:
        function(raw)
    assert caught.value.code == "gateway_execution_" + suffix
    assert caught.value.args == (caught.value.code,)
    assert caught.value.__suppress_context__


def test_valid_records_and_pure_correspondence():
    a, b = wire(challenge()), signed(capture())
    decoded = decode_execution_challenge(a)
    assert decoded.raw_bytes is a and decoded.challenge_sha256 == sha256(a).hexdigest()
    assert decode_execution_capture(b).raw_bytes is b
    assert check_execution_capture_correspondence(a, wire(profile()), b) is None
    assert b"challenge" not in repr(decoded).encode()
    with pytest.raises(FrozenInstanceError):
        decoded.raw_bytes = b"changed"
    detached = json.loads(decoded.raw_bytes)
    detached["challenge_id"] = "changed"
    assert decoded.raw_bytes == a


@pytest.mark.parametrize(
    "decoder,factory,encode",
    [(decode_execution_challenge, challenge, wire), (decode_execution_capture, capture, signed)],
)
def test_closed_top_level_and_nested_records(decoder, factory, encode):
    valid = json.loads(encode(factory()))
    for key in valid:
        value = deepcopy(valid)
        del value[key]
        refusal(decoder, wire(value))
    refusal(decoder, wire({**valid, "extra": None}))
    if decoder is decode_execution_capture:
        for nested in ("python", "process"):
            for key in valid[nested]:
                value = deepcopy(valid)
                del value[nested][key]
                refusal(decoder, signed(value))


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "{}",
        bytearray(b"{}"),
        memoryview(b"{}"),
        b"",
        b"\xff",
        b"null",
        b"[]",
        b'{"x":1,"x":2}',
        b'{"x":"\\ud800"}',
        b'{"x":NaN}',
        b"{" + b"[" * 40,
    ],
)
def test_malformed_wire(raw):
    refusal(decode_execution_challenge, raw)


def test_subclass_wire_refuses():
    class Derived(bytes):
        pass

    refusal(decode_execution_challenge, Derived(wire(challenge())))


@pytest.mark.parametrize(
    "decoder,size", [(decode_execution_challenge, 8192), (decode_execution_capture, 65536)]
)
def test_envelope_limits(decoder, size):
    refusal(decoder, b" " * size)
    refusal(decoder, b" " * (size + 1), "record_bounds")


@pytest.mark.parametrize(
    "change",
    [
        lambda raw: raw + b"\n",
        lambda raw: b" " + raw,
        lambda raw: raw.replace(b'"boot"', b'"\\u0062oot"'),
        lambda raw: raw.replace(b'"recovery_generation":0', b'"recovery_generation":-0'),
    ],
)
def test_noncanonical_wire(change):
    refusal(decode_execution_challenge, change(wire(challenge())), "record_noncanonical")


@pytest.mark.parametrize(
    "key",
    [
        "schema_version",
        "registration_revision",
        "designation_revision",
        "boot_epoch",
        "fence_revision",
        "recovery_generation",
    ],
)
@pytest.mark.parametrize("value", [True, False, -1, "1", 2**53])
def test_challenge_counter_types(key, value):
    refusal(decode_execution_challenge, wire({**challenge(), key: value}))


@pytest.mark.parametrize(
    "value", ["", "x" * 513, "é" * 257, "x\x00", "x\n", "x\x7f", "x\x85", None]
)
def test_identifier_utf8_bounds_and_controls(value):
    refusal(decode_execution_challenge, wire({**challenge(), "challenge_id": value}))


def test_id_512_bytes_and_recovery_zero():
    value = {**challenge(), "challenge_id": "é" * 256}
    assert decode_execution_challenge(wire(value)).raw_bytes == wire(value)


@pytest.mark.parametrize(
    "instant",
    [
        "1900-02-29T00:00:00.000000Z",
        "2000-02-30T00:00:00.000000Z",
        "0000-01-01T00:00:00.000000Z",
        "2000-01-01T24:00:00.000000Z",
        "2000-01-01T00:00:60.000000Z",
        "２０００-01-01T00:00:00.000000Z",
        "2000-01-01T00:00:00.00000Z",
        "2000-01-01T00:00:00.000000+00:00",
    ],
)
def test_calendar_validation(instant):
    refusal(decode_execution_challenge, wire({**challenge(), "issued_at": instant}))
    refusal(decode_execution_capture, signed({**capture(), "started_at": instant}))


@pytest.mark.parametrize(
    "expiry",
    ["2000-02-29T12:00:00.000000Z", "2000-02-29T11:59:59.999999Z", "2000-02-29T12:00:30.000001Z"],
)
def test_challenge_interval(expiry):
    refusal(decode_execution_challenge, wire({**challenge(), "expires_at": expiry}))


@pytest.mark.parametrize(
    "key,value",
    [
        ("implementation", None),
        ("implementation", "pypy"),
        ("cache_tag", None),
        ("cache_tag", "cpython-313"),
        ("soabi", None),
        ("soabi", "cpython-312-aarch64-linux-gnu"),
        ("version", "3.12.01"),
        ("version", "3.12.0rc1"),
        ("version", "3.12." + "1" * 252),
        ("isolated", 1),
        ("isolated", 0),
        ("no_site", 1),
        ("no_site", None),
    ],
)
def test_python_scalar_closure(key, value):
    record = capture()
    record["python"][key] = value
    refusal(decode_execution_capture, signed(record))


def test_python_256_byte_version_and_false_flags_are_observations():
    record = capture()
    record["python"].update(version="3.12." + "1" * 251, isolated=False, no_site=False)
    assert decode_execution_capture(signed(record))
    with pytest.raises(ExecutionCaptureError, match="gateway_execution_capture_correspondence"):
        check_execution_capture_correspondence(wire(challenge()), wire(profile()), signed(record))


@pytest.mark.parametrize("value", [True, 1, 0, None, "false"])
@pytest.mark.parametrize("key", ["authority_granted", "runtime_qualified"])
def test_authority_flags_remain_exact_false(key, value):
    refusal(decode_execution_capture, signed({**capture(), key: value}))


@pytest.mark.parametrize("value", ["", "01", "-1", "+1", "1.0", "18446744073709551616", 1, True])
def test_unsigned_decimal_grammar(value):
    refusal(decode_execution_capture, signed({**capture(), "elapsed_ns": value}))


def test_kernel_unsigned_boundaries_and_positive_fields():
    record = capture()
    record["elapsed_ns"] = "18446744073709551615"
    record["process"]["start_ticks"] = "18446744073709551615"
    record["process"]["namespaces"][0]["device"] = "18446744073709551615"
    assert decode_execution_capture(signed(record))
    record["process"]["start_ticks"] = "0"
    refusal(decode_execution_capture, signed(record))
    record = capture()
    record["process"]["namespaces"][0]["inode"] = "0"
    refusal(decode_execution_capture, signed(record))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(pid=True),
        lambda p: p.update(pid=0),
        lambda p: p.update(pid=2**31),
        lambda p: p.update(host_boot_id="12345678-1234-1234-1234-123456789ABC"),
        lambda p: p["namespaces"].reverse(),
        lambda p: p["namespaces"].pop(),
        lambda p: p["namespaces"][0].update(extra=True),
    ],
)
def test_process_record_closure(mutate):
    record = capture()
    mutate(record["process"])
    refusal(decode_execution_capture, signed(record))


@pytest.mark.parametrize(
    "controllers",
    [
        [],
        ["cpu", "cpu"],
        ["name=a", "name=b"],
        ["CPU"],
        ["cpu "],
        [""],
        ["a" * 65],
        [f"c{i:02}" for i in range(33)],
        ["memory", "cpu"],
    ],
)
def test_controller_limits_and_order(controllers):
    record = capture()
    record["process"]["cgroup_memberships"] = [
        dict(hierarchy_id=1, controllers=controllers, path="/")
    ]
    refusal(decode_execution_capture, signed(record))


def test_valid_named_combined_and_32_controllers():
    record = capture()
    record["process"]["cgroup_memberships"] = [
        dict(hierarchy_id=1, controllers=["cpu", "name=" + "a" * 59], path="/x:y"),
        dict(hierarchy_id=2, controllers=[f"c{i:02}" for i in range(32)], path="/"),
    ]
    assert decode_execution_capture(signed(record))


@pytest.mark.parametrize(
    "path", ["relative", "//", "/a//b", "/a/./b", "/a/..", "/a\n", "/" + "x" * 4096]
)
def test_path_grammar(path):
    record = capture()
    record["process"]["cgroup_memberships"][0]["path"] = path
    refusal(decode_execution_capture, signed(record))


def test_membership_count_uniqueness_and_canonical_order():
    record = capture()
    record["process"]["cgroup_memberships"] = [
        dict(hierarchy_id=i, controllers=["cpu"], path="/") for i in range(1, 65)
    ]
    assert decode_execution_capture(signed(record))
    record["process"]["cgroup_memberships"].append(
        dict(hierarchy_id=65, controllers=["cpu"], path="/")
    )
    refusal(decode_execution_capture, signed(record))
    record["process"]["cgroup_memberships"] = [
        dict(hierarchy_id=0, controllers=[], path="/a"),
        dict(hierarchy_id=0, controllers=[], path="/b"),
    ]
    refusal(decode_execution_capture, signed(record))


def test_digest_tampering_and_timing_correspondence():
    original = json.loads(signed(capture()))
    original["elapsed_ns"] = "251"
    refusal(decode_execution_capture, wire(original))
    for key, value in [
        ("challenge_sha256", "0" * 64),
        ("process_profile_sha256", "0" * 64),
        ("finished_at", challenge()["expires_at"]),
        ("started_at", "2000-02-29T11:59:59.999999Z"),
    ]:
        with pytest.raises(ExecutionCaptureError, match="gateway_execution_capture_correspondence"):
            check_execution_capture_correspondence(
                wire(challenge()), wire(profile()), signed({**capture(), key: value})
            )
    refusal(
        decode_execution_capture,
        signed({**capture(), "finished_at": "2000-02-29T12:00:00.000000Z"}),
    )


def test_detached_decoding_and_correspondence_do_not_perform_io(monkeypatch):
    import builtins
    from pathlib import Path

    raw_challenge, raw_profile, raw_capture = wire(challenge()), wire(profile()), signed(capture())

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected I/O")

    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(Path, "read_text", forbidden)
    assert check_execution_capture_correspondence(raw_challenge, raw_profile, raw_capture) is None
