"""Pure receipt checks use synthetic records and perform no coordination."""

from copy import deepcopy

import pytest
from tests.unit.test_control_attempt_authority import matching_launch

from ai_support.contracts import canonical_json
from ai_support.deployment_control import control_receipt as receipt
from ai_support.deployment_control.control_launch_intent import digest


def intent():
    return matching_launch()[0]


def call(index=1, kind="gateway_boot", state="pending"):
    selector = {"operation_id": f"call-{index}"}
    if kind == "model_probe":
        selector.update(tenant_id="tenant", application_project_id="project")
    else:
        selector.update(
            registration_id="gateway",
            load_id="load" if kind == "load_acknowledge" else None,
            publication_id="publication" if kind == "load_prepare" else None,
        )
    return dict(
        index=index,
        kind=kind,
        request_sha256=digest(str(index).encode()),
        peer_sha256="a" * 64,
        selector=selector,
        state=state,
        evidence_sha256="b" * 64 if state == "known" else None,
    )


def record(state="prepared", calls=None):
    original = matching_launch()[1]
    bootstrap = original["bootstrap"]
    current = original["current"]
    resources = {}
    for key in ("job", "pod", "service", "ingress_policy", "api_egress_policy"):
        pin = bootstrap.get(key, dict(name=key.replace("_", "-"), uid=f"uid-{key}"))
        resources[key] = dict(pin, resource_version="opaque")
    terminal = None
    if state in ("observed", "failed"):
        terminal = dict(
            current_head_revision=current["head_revision"],
            desired_generation=current["desired_generation"],
            import_sha256=current["import_sha256"],
            recovery_generation=current["recovery_generation"],
            outcome_sha256="a" * 64,
        )
    return dict(
        format="aep.protected-control-receipt.v1",
        authority_sha256=digest(canonical_json(original)),
        intent_sha256=intent().sha256,
        namespace_uid=bootstrap["control_namespace"]["uid"],
        lease_uid="lease",
        operation_id=original["attempt"]["operation_id"],
        attempt_id=original["attempt"]["attempt_id"],
        state=state,
        resources=resources,
        calls=[] if calls is None else calls,
        terminal=terminal,
    )


def parse(value):
    return receipt.parse_control_receipt(canonical_json(value))


def refuse(value):
    with pytest.raises(receipt.ControlReceiptError, match="^control_receipt_invalid$"):
        parse(value)


@pytest.mark.parametrize(
    "state", ["prepared", "submitted", "draining", "observed", "failed", "unknown"]
)
def test_parse_and_join(state):
    calls = [] if state == "prepared" else [call(state="known")]
    value = record(state, calls)
    raw = canonical_json(value)
    assert parse(value) == value
    receipt.join_control_receipt(
        intent(), canonical_json(matching_launch()[1]), raw, lease_uid="lease"
    )
    parse(value)["resources"].clear()
    assert parse(value) == value


def test_closed_wire_and_fields(monkeypatch):
    value = record("observed", [call(state="known"), call(2, "model_probe", "known")])
    raw = canonical_json(value)
    for invalid in (
        None,
        bytearray(raw),
        raw + b"\n",
        b"\xff",
        b"[]",
        b'{"bad":NaN}',
        raw.replace(b'"index":1', b'"index":1,"index":1'),
    ):
        with pytest.raises(receipt.ControlReceiptError):
            receipt.parse_control_receipt(invalid)

    def walk(node):
        if type(node) is list:
            for item in node:
                walk(item)
        elif type(node) is dict:
            node["extra"] = "unexpected"
            refuse(value)
            del node["extra"]
            for k in tuple(node):
                saved = node.pop(k)
                refuse(value)
                node[k] = saved
                walk(saved)

    walk(value)

    def unexpected(*args, **kwargs):
        pytest.fail("oversized record reached decoder")

    monkeypatch.setattr(receipt, "strict_json", unexpected)
    with pytest.raises(receipt.ControlReceiptError):
        receipt.parse_control_receipt(b" " * 16385)


@pytest.mark.parametrize(
    "path,new",
    [
        ("format", "foundation"),
        ("state", "reopened"),
        ("authority_sha256", "A" * 64),
        ("namespace_uid", ""),
        ("resources.job.resource_version", "bad version"),
        ("resources.pod.name", "invalid.name."),
        ("resources.ingress_policy.uid", "?"),
        ("terminal.current_head_revision", True),
        ("terminal.desired_generation", 0),
        ("terminal.recovery_generation", "bad\x1f"),
        ("terminal.import_sha256", "f" * 63),
        ("terminal.outcome_sha256", None),
    ],
)
def test_refuse_invalid_values(path, new):
    value = record("observed", [call(state="known")])
    *keys, last = path.split(".")
    at = value
    for key in keys:
        at = at[key]
    at[last] = new
    refuse(value)


def test_calls_and_terminal_states():
    pending = call()
    known = call(state="known")
    unknown = call(state="unknown")
    full = [
        call(i, k)
        for i, k in enumerate(
            ("gateway_boot", "load_prepare", "load_acknowledge", "model_probe"), 1
        )
    ]
    value = record("submitted", full)
    assert parse(value) == value
    assert parse(record("unknown", [unknown]))["calls"] == [unknown]
    for bad in (
        [dict(pending, index=True)],
        [dict(pending, index=0)],
        [dict(pending, index=5)],
        [dict(pending, kind="status")],
        [dict(pending, state="success")],
        [dict(pending, evidence_sha256="a" * 64)],
        [dict(known, evidence_sha256=None)],
        [dict(pending, selector=dict(pending["selector"], load_id="invalid"))],
        [dict(pending, kind="load_prepare")],
        [dict(pending, kind="load_acknowledge")],
        [dict(pending, kind="model_probe")],
        [dict(pending, peer_sha256=None)],
        [pending, pending],
        [call(2), pending],
        [pending, dict(pending, index=2)],
        full + [call(5)],
    ):
        refuse(record("submitted", bad))
    for bad in (
        record("prepared", [pending]),
        record("observed", [pending]),
        record("failed", [unknown]),
        record("failed"),
        dict(record("observed"), terminal=None),
        dict(record("submitted"), terminal=record("observed")["terminal"]),
    ):
        refuse(bad)


def test_receipt_requires_exact_originals():
    original = canonical_json(matching_launch()[1])
    value = record("observed", [call(state="known")])

    def check(changed):
        with pytest.raises(receipt.ControlReceiptError):
            receipt.join_control_receipt(
                intent(), original, canonical_json(changed), lease_uid="lease"
            )

    for key in (
        "authority_sha256",
        "intent_sha256",
        "operation_id",
        "attempt_id",
        "namespace_uid",
        "lease_uid",
    ):
        check(dict(value, **{key: "e" * 64}))
    for key in ("job", "pod"):
        for field in ("name", "uid"):
            changed = deepcopy(value)
            changed["resources"][key][field] = "other"
            check(changed)
    for key in (
        "current_head_revision",
        "desired_generation",
        "import_sha256",
        "recovery_generation",
    ):
        changed = deepcopy(value)
        old = changed["terminal"][key]
        changed["terminal"][key] = old + 1 if isinstance(old, int) else "e" * 64
        check(changed)
    altered = matching_launch()[1]
    altered["attempt"]["attempt_id"] = "other"
    raw = canonical_json(altered)
    with pytest.raises(receipt.ControlReceiptError):
        receipt.join_control_receipt(
            intent(),
            raw,
            canonical_json(dict(value, authority_sha256=digest(raw), attempt_id="other")),
            lease_uid="lease",
        )


def transition(old, new):
    return receipt.check_control_transition(canonical_json(old), canonical_json(new))


def test_only_admitted_state_edges():
    states = ("prepared", "submitted", "draining", "observed", "failed", "unknown")
    for source in states:
        for target in states:
            calls = [] if "prepared" in (source, target) else [call(state="known")]
            old, new = record(source, calls), record(target, calls)
            if (source, target) in {
                ("prepared", "submitted"),
                ("submitted", "draining"),
                ("draining", "observed"),
                ("draining", "failed"),
                ("prepared", "unknown"),
                ("submitted", "unknown"),
                ("draining", "unknown"),
            }:
                assert transition(old, new) is None
            else:
                with pytest.raises(receipt.ControlReceiptError):
                    transition(old, new)


def test_only_one_pending_append_or_readback():
    before = record("submitted", [call()])
    after = record("submitted", [call(state="known")])
    assert transition(record("submitted"), before) is None
    assert transition(before, after) is None
    assert transition(before, record("submitted", [call(), call(2)])) is None
    for old, new in (
        (after, before),
        (before, record("submitted")),
        (record("submitted"), after),
        (before, record("submitted", [call(), call(2), call(3)])),
        (before, record("submitted", [call(2), call(3)])),
        (before, record("submitted", [dict(call(state="known"), peer_sha256="d" * 64)])),
        (after, record("submitted", [dict(call(state="known"), evidence_sha256="d" * 64)])),
        (after, record("draining", [call()])),
        (before, dict(after, lease_uid="another")),
        (
            before,
            dict(
                after,
                resources={
                    **after["resources"],
                    "service": dict(after["resources"]["service"], resource_version="other"),
                },
            ),
        ),
        (
            record("submitted", [call(), call(2)]),
            record("submitted", [call(state="known"), call(2, state="known")]),
        ),
    ):
        with pytest.raises(receipt.ControlReceiptError):
            transition(old, new)


def propose(old, reference):
    return receipt.propose_control_call(
        canonical_json(old),
        kind=reference["kind"],
        selector=reference["selector"],
        request_sha256=reference["request_sha256"],
        peer_sha256=reference["peer_sha256"],
    )


def test_proposals_reuse_only_exact_retries_even_when_full():
    calls = [call(i) for i in range(1, 5)]
    for index, entry in enumerate(calls):
        candidate = propose(record("submitted", calls[:index]), entry)
        assert candidate == canonical_json(record("submitted", calls[: index + 1]))
    full = record("submitted", calls)
    assert propose(full, calls[1]) == canonical_json(full)
    known = record("submitted", [call(state="known")])
    assert propose(known, call()) == canonical_json(known)
    for changed in (
        dict(call(), peer_sha256="f" * 64),
        dict(call(), request_sha256="f" * 64),
        dict(call(), selector=dict(call()["selector"], registration_id="different")),
        call(kind="model_probe"),
    ):
        with pytest.raises(receipt.ControlReceiptError):
            propose(known, changed)
    for old in (
        full,
        record("submitted", [call(4)]),
        record("prepared"),
        record("unknown"),
        record("draining"),
    ):
        with pytest.raises(receipt.ControlReceiptError):
            propose(old, call(5))
    with pytest.raises(receipt.ControlReceiptError):
        propose(record("submitted"), dict(call(), selector=None))


def test_uncertain_calls_stop_new_work_and_preserve_attribution():
    uncertain = call(state="unknown")
    for state in ("submitted", "draining"):
        refuse(record(state, [uncertain]))
        assert transition(record(state, [call()]), record("unknown", [uncertain])) is None
        for changed in (dict(uncertain, peer_sha256="1" * 64), call(state="known")):
            with pytest.raises(receipt.ControlReceiptError):
                transition(record(state, [call()]), record("unknown", [changed]))
    with pytest.raises(receipt.ControlReceiptError):
        transition(record("submitted", [call(state="known")]), record("unknown", [uncertain]))


def test_call_cannot_use_installation_identity():
    planned, original = matching_launch()
    for value in (
        original["parent"]["installation_id"],
        original["parent"]["installation_operation_id"],
    ):
        entry = call()
        entry["selector"]["operation_id"] = value
        with pytest.raises(receipt.ControlReceiptError):
            receipt.join_control_receipt(
                planned,
                canonical_json(original),
                canonical_json(record("submitted", [entry])),
                lease_uid="lease",
            )


def test_conflicting_resource_identities_refused():
    value = record()
    value["resources"]["api_egress_policy"]["uid"] = value["resources"]["service"]["uid"]
    refuse(value)


@pytest.mark.parametrize("field", ["lease_uid", "service", "ingress_policy", "api_egress_policy"])
@pytest.mark.parametrize(
    "collision", ["service_account", "cluster_namespace", "storage_secret", "material"]
)
def test_join_rejects_cross_record_uid_collisions(field, collision):
    planned, original = matching_launch()
    if collision == "material":
        uid = original["materials"]["session-secret"]["secret_uid"]
    elif collision == "storage_secret":
        uid = original["delivery"]["owner"]["storage_secret"]["uid"]
    else:
        uid = original["bootstrap"][collision]["uid"]
    value = record()
    if field == "lease_uid":
        value[field] = uid
    else:
        value["resources"][field]["uid"] = uid
    assert parse(value) == value
    with pytest.raises(receipt.ControlReceiptError):
        receipt.join_control_receipt(
            planned, canonical_json(original), canonical_json(value), lease_uid=value["lease_uid"]
        )
