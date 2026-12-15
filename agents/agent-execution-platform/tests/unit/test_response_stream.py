"""Exercise the existing runtime scenarios on actual transport frames."""

import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest
from tests.unit.test_model_policy_oracle import fixture

from ai_support.contracts import canonical_json, strict_json
from ai_support.response_stream import check_response_stream

RUNTIME = json.loads(
    (Path(__file__).parents[2] / "docs/contracts/fixtures/runtime.json").read_bytes()
)
CASES = {
    row["name"]: row
    for row in RUNTIME["cases"]
    if not row["patches"]
    or any(
        p["path"][0] in ("events", "wire_limits", "tool_schemas", "allowed_tools")
        for p in row["patches"]
    )
}
EVENT_SCHEMA = {"type": "object", "properties": {"type": {"type": "string"}}, "required": ["type"]}


def pin(raw):
    return sha256(raw).hexdigest()


def state(name="valid-fragmented-call"):
    trial = deepcopy(RUNTIME["base"])
    for patch in CASES[name]["patches"]:
        parent = trial
        for key in patch["path"][:-1]:
            parent = parent[key]
        parent[patch["path"][-1]] = deepcopy(patch["value"])
    return trial


def frame(event):
    return (
        b"data:" + json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode() + b"\n\n"
    )


def original(trial, *, schema=EVENT_SCHEMA):
    _, wire, _, _ = fixture()
    wire.update(trial["wire_limits"])
    events = canonical_json(schema)
    wire.update(event_schema_sha256=pin(events))
    manifest = canonical_json(
        [
            {"type": "function", "name": name, "parameters": trial["tool_schemas"][name]}
            for name in trial["allowed_tools"]
            if name in trial["tool_schemas"]
        ]
    )
    raw = canonical_json(wire)
    return dict(
        request_id="request-1",
        model="fixture-model",
        wire=raw,
        verified_wire_sha256=pin(raw),
        event_schema=events,
        event_schema_artifact_id=wire["event_schema_artifact_id"],
        tool_manifest=manifest,
        tool_manifest_sha256=pin(manifest),
        chunks=tuple(map(frame, trial["events"])),
        transport_closed=lambda: True,
    )


@pytest.mark.parametrize("name", list(CASES))
def test_frozen_scenarios(name):
    trial = state(name)
    source = original(trial)
    before = deepcopy(source)
    if CASES[name]["expected_errors"]:
        with pytest.raises(ValueError, match="^Responses stream rejected$"):
            check_response_stream(**source)
    else:
        result = check_response_stream(**source)
        (call,) = result.calls
        assert (result.request_id, result.response_id) == ("request-1", "response-a")
        assert (call.item_id, call.call_id, call.name) == ("item-a", "call-a", "get_task_context")
        assert call.arguments == trial["events"][-2]["item"]["arguments"].encode()
        assert strict_json(result.usage) == trial["events"][-1]["response"]["usage"]
        assert result.stream_sha256 == pin(b"".join(source["chunks"]))
        assert "get_task_context" not in repr(result)
    assert source == before


def numbered():
    trial = state()
    for n, event in enumerate(trial["events"]):
        event.update(sequence_number=n, response_id="response-a")
        if n not in (0, 6):
            event["output_index"] = 0
    return trial


def test_one_byte_chunks_and_ordered_transport_close():
    trial = numbered()
    parts = original(trial)
    raw = b"".join(
        b"event: " + event["type"].encode() + b"\n" + frame(event) for event in trial["events"]
    )
    progress = []

    def read():
        for value in raw:
            assert not progress
            yield bytes([value])
        progress.append("end")

    def closed():
        assert progress == ["end"]
        progress.append("confirmed")
        return True

    batch = check_response_stream(**{**parts, "chunks": read(), "transport_closed": closed})
    assert batch.stream_sha256 == pin(raw)
    assert progress == ["end", "confirmed"]


@pytest.mark.parametrize(
    "change",
    [
        "sequence",
        "duplicate",
        "missing",
        "boolean",
        "late",
        "index",
        "response",
        "initial",
        "terminal",
        "identity",
        "model",
        "status",
        "arguments",
        "name",
        "call",
        "output",
        "nested",
        "error",
        "refusal",
        "extra",
        "delta",
        "unknown",
    ],
)
def test_matching_schema_alone_never_authorizes_a_bad_event(change):
    trial = numbered()
    events = trial["events"]
    if change == "sequence":
        events[2]["sequence_number"] = 88
    if change == "duplicate":
        events[3]["sequence_number"] = 2
    if change == "missing":
        del events[4]["sequence_number"]
    if change == "boolean":
        events[0]["sequence_number"] = False
    if change == "late":
        del events[0]["sequence_number"]
    if change == "index":
        events[3]["output_index"] = 1
    if change == "response":
        events[4]["response_id"] = "foreign"
    if change == "initial":
        events[0]["response_id"] = "foreign"
    if change == "terminal":
        events[-1]["response"]["id"] = "foreign"
    if change == "identity":
        events[1]["item"]["id"] = " "
    if change == "model":
        events[-1]["response"]["model"] = "foreign"
    if change == "status":
        events[0]["response"]["status"] = "failed"
    if change == "arguments":
        events[1]["item"]["arguments"] = "{}"
    if change == "name":
        events[4]["name"] = "foreign"
    if change == "call":
        events[5]["item"]["call_id"] = "foreign"
    if change == "output":
        events[-1]["response"]["output"] = []
    if change == "nested":
        events[-1]["response"]["output"][0]["arguments"] = "{ }"
    if change == "error":
        events[-1]["response"]["error"] = {}
    if change == "refusal":
        events[-1]["response"]["refusal"] = "declined"
    if change == "extra":
        events.append(deepcopy(events[-1]))
    if change == "delta":
        events[2]["delta"] = 1
    if change == "unknown":
        events[2]["type"] = "response.unknown"
    with pytest.raises(ValueError, match="^Responses stream rejected$"):
        check_response_stream(**original(trial))


@pytest.mark.parametrize(
    "change",
    [
        "unfinished",
        "no_close",
        "non_boolean",
        "timeout",
        "late_error",
        "trailing",
        "event_tag",
        "data",
        "extra_line",
        "duplicate_json",
        "empty",
        "invalid_unicode",
    ],
)
def test_transport_termination_is_a_separate_boundary(change):
    source = original(state())
    raw = b"".join(source["chunks"])
    if change == "unfinished":
        raw = raw[:-1]
    if change == "no_close":
        source["transport_closed"] = lambda: False
    if change == "non_boolean":
        source["transport_closed"] = lambda: 1
    if change == "trailing":
        raw += b"invalid\n\n"
    if change == "event_tag":
        raw = b"event: response.failed\n" + raw
    if change == "data":
        raw = b"id:" + raw[5:]
    if change == "extra_line":
        raw = b"event: response.created\nid: id\n" + raw
    if change == "duplicate_json":
        raw = raw.replace(b"data:{", b'data:{"type":"response.created",', 1)
    if change == "empty":
        raw = b""
    if change == "invalid_unicode":
        raw = raw.replace(b"call-a", b"\xff")

    def parts():
        yield raw
        if change == "timeout":
            raise TimeoutError("missing response close")
        if change == "late_error":
            raise OSError("late failure")

    with pytest.raises(ValueError, match="^Responses stream rejected$"):
        check_response_stream(**{**source, "chunks": parts()})


def test_unknown_usage_does_not_invent_billing():
    trial = numbered()
    del trial["events"][-1]["response"]["usage"]
    assert check_response_stream(**original(trial)).usage is None


@pytest.mark.parametrize(
    "change",
    [
        "wire",
        "event",
        "manifest",
        "artifact",
        "schema",
        "remote",
        "draft",
        "bytes",
        "duplicate",
        "empty",
        "tools",
        "list",
        "id",
    ],
)
def test_current_pins_and_schemas(change):
    schema = deepcopy(EVENT_SCHEMA)
    if change == "draft":
        schema["$schema"] = "urn:unknown"
    if change == "remote":
        schema["$ref"] = "https://example.invalid/unavailable"
    if change == "schema":
        schema["required"].append("unavailable")
    source = original(state(), schema=schema)
    if change == "wire":
        source["verified_wire_sha256"] = "0" * 64
    if change == "event":
        source["event_schema"] = b"{}"
    if change == "artifact":
        source["event_schema_artifact_id"] = "different"
    if change == "manifest":
        source["tool_manifest_sha256"] = "1" * 64
    if change == "id":
        source["request_id"] = None
    if change in ("bytes", "duplicate", "empty", "tools", "list"):
        raw = source["tool_manifest"]
        if change == "bytes":
            raw += b" "
        if change == "duplicate":
            raw = canonical_json(strict_json(raw) * 2)
        if change == "empty":
            raw = b"[]"
        if change == "tools":
            raw = raw.replace(b'"function"', b'"hosted"')
        if change == "list":
            raw = b"{}"
        source.update(tool_manifest=raw, tool_manifest_sha256=pin(raw))
    with pytest.raises(ValueError, match="^Responses stream rejected$"):
        check_response_stream(**source)


def parallel(second='{"x":"two"}'):
    trial = state()
    original_events = trial["events"]
    start, *items, end = original_events
    trial["tool_schemas"]["get_task_context"] = {
        "type": "object",
        "required": ["x"],
        "properties": {"x": {"type": "string"}},
        "additionalProperties": False,
    }
    left, right = deepcopy(items), deepcopy(items)
    for index, (events, arguments) in enumerate(((left, '{ "x": "café" }'), (right, second))):
        for row in events:
            row["output_index"] = index
        for item in (events[0]["item"], events[-1]["item"]):
            item.update(id=f"item-{index}", call_id=f"call-{index}")
        for row in events[1:-1]:
            row["item_id"] = f"item-{index}"
        events[1]["delta"] = arguments[:4]
        events[2]["delta"] = arguments[4:]
        events[3]["arguments"] = events[4]["item"]["arguments"] = arguments
    end["response"]["output"] = [deepcopy(side[-1]["item"]) for side in (left, right)]
    trial["events"] = [start, *left[:2], *right[:2], left[2], *right[2:], *left[3:], end]
    return trial


def test_interleaving_preserves_call_identity_and_bytes_in_output_order():
    source = original(parallel())
    raw = b"".join(source["chunks"])
    source["chunks"] = (raw[i : i + 1] for i in range(len(raw)))
    batch = check_response_stream(**source)
    assert [(call.name, call.call_id, call.item_id, call.arguments) for call in batch.calls] == [
        ("get_task_context", "call-0", "item-0", '{ "x": "café" }'.encode()),
        ("get_task_context", "call-1", "item-1", b'{"x":"two"}'),
    ]


@pytest.mark.parametrize(
    "second", ["[]", '{"x":3}', '{"x":"two","x":"two"}', '{"x":NaN}', '{"x":1e999}', "{}", ""]
)
def test_invalid_sibling_blocks_whole_batch(second):
    with pytest.raises(ValueError, match="^Responses stream rejected$"):
        check_response_stream(**original(parallel(second)))


@pytest.mark.parametrize(
    "change",
    [
        "call_id",
        "item_id",
        "index",
        "name",
        "final_index",
        "closed",
        "cross",
        "terminal",
        "duplicate",
    ],
)
def test_all_present_identities_must_agree_with_the_active_call(change):
    trial = parallel()
    events = trial["events"]
    if change == "call_id":
        events[4]["call_id"] = "call-0"
    if change == "item_id":
        events[3]["item_id"] = "item-0"
    if change == "index":
        events[4]["output_index"] = 0
    if change == "name":
        events[4]["name"] = "not_admitted"
    if change == "final_index":
        events[-2]["output_index"] = 1
    if change == "closed":
        events.insert(-1, deepcopy(events[-2]))
    if change == "cross":
        events[4]["item_id"] = "item-0"
    if change == "terminal":
        events[-1]["response"]["output"].reverse()
    if change == "duplicate":
        events[3]["item"]["call_id"] = "call-0"
    with pytest.raises(ValueError, match="^Responses stream rejected$"):
        check_response_stream(**original(trial))


def progress_case():
    trial = numbered()
    progress = deepcopy(trial["events"][0])
    progress["type"] = "response.in_progress"
    progress["response"].update(status="in_progress", model="fixture-model", output=[], store=False)
    trial["events"].insert(1, progress)
    for index, row in enumerate(trial["events"]):
        row["sequence_number"] = index
    return trial


def test_progress_event_belongs_to_the_open_response_and_releases_nothing():
    trial = progress_case()
    assert check_response_stream(**original(trial)).calls[0].arguments == b"{}"
    trial["events"] = trial["events"][:2]
    with pytest.raises(ValueError, match="^Responses stream rejected$"):
        check_response_stream(**original(trial))


@pytest.mark.parametrize("failure", ["late", "duplicate", "model", "partial", "foreign", "status"])
def test_progress_never_restarts_the_current_attempt(failure):
    trial = progress_case()
    rows = trial["events"]
    response = rows[1]["response"]
    if failure == "late":
        rows.insert(3, rows.pop(1))
    if failure == "duplicate":
        rows.insert(1, deepcopy(rows[1]))
    if failure == "model":
        response["model"] = "different"
    if failure == "partial":
        response["output"] = [rows[2]["item"]]
    if failure == "foreign":
        response["id"] = "another"
    if failure == "status":
        response["status"] = "completed"
    for index, row in enumerate(rows):
        row["sequence_number"] = index
    with pytest.raises(ValueError, match="^Responses stream rejected$"):
        check_response_stream(**original(trial))


@pytest.mark.parametrize(
    "field,value",
    [
        ("store", True),
        ("background", True),
        ("truncation", "auto"),
        ("previous_response_id", "other"),
        ("conversation", {"id": "different"}),
    ],
)
@pytest.mark.parametrize("position", [0, -1])
def test_echoed_settings_cannot_contradict_the_approved_request(field, value, position):
    trial = numbered()
    trial["events"][position]["response"][field] = value
    with pytest.raises(ValueError, match="^Responses stream rejected$"):
        check_response_stream(**original(trial))
