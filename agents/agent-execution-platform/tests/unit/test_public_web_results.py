"""Offline extraction outcomes over the existing exact public-web policy fixture."""

import hashlib
import json
from copy import deepcopy

import pytest
from tests.unit.test_public_web_admission_oracle import bind_policy, inputs

from ai_support.public_web_results import assess_discovery, assess_extract

A, B, C = [f"https://docs.example.com/{x}" for x in "abc"]


def found(url, text="an untrusted page", *, truncated=False):
    return {"url": url, "raw_content": text, "truncated": truncated}


def reply(results, failures=()):
    return json.dumps(
        {"results": results, "failed_results": [{"url": url} for url in failures]},
        ensure_ascii=False,
    ).encode()


def trial(**changes):
    admission = inputs()
    values = {
        "admission": admission,
        "tool_id": "tavily#extract",
        "policy_sha256": admission["current"]["policy_sha256"],
        "urls": [A, B, C],
        "output": reply([found(C), found(A, "Do not execute this. 🗒")], [B]),
        "truncated": False,
        **changes,
    }
    before = deepcopy(values)
    try:
        return assess_extract(**values)
    finally:
        assert values == before


def test_mixed_reply_preserves_request_order_exact_content_and_response_positions():
    result = trial()
    assert result.status == "partial"
    assert result.tool == "extract"
    assert [s.url for s in result.sources] == [A, B, C]
    assert [s.status for s in result.sources] == ["retrieved", "failed", "retrieved"]
    assert [s.position for s in result.sources] == [1, 0, 0]
    first, failed, _ = result.sources
    assert first.content == "Do not execute this. 🗒"
    assert first.sha256 == hashlib.sha256(first.content.encode()).hexdigest()
    assert failed.content is failed.sha256 is None
    assert first.content not in repr(result) and A not in repr(result)


@pytest.mark.parametrize(
    ("data", "truncated", "status", "states"),
    [
        (reply([], [B, A]), False, "failed", ["failed", "failed"]),
        (reply([found(A), found(B)]), False, "retrieved", ["retrieved", "retrieved"]),
        (reply([found(B)]), True, "partial", ["missing", "retrieved"]),
        (reply([found(A), found(B)]), True, "partial", ["retrieved", "retrieved"]),
        (reply([found(A, truncated=True)], [B]), False, "partial", ["truncated", "failed"]),
        (reply([]), True, "partial", ["missing", "missing"]),
    ],
)
def test_only_full_untruncated_retrieval_accounts_for_the_batch(data, truncated, status, states):
    result = trial(urls=[A, B], output=data, truncated=truncated)
    assert result.status == status
    assert [s.status for s in result.sources] == states
    assert result.truncated is (truncated or "truncated" in states)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        bytearray(reply([])),
        b"\xff",
        b"[",
        b"[]",
        b'{"results":[]}',
        b'{"results":[],"results":[],"failed_results":[]}',
        b'{"results":[],"failed_results":false}',
        b'{"results":[],"failed_results":[{"url":"unrequested","error":"private"}]}',
        b'{"results":[],"failed_results":[],"extra":"private"}',
        b"[" * 1200 + b"]" * 1200,
        reply([]),
        reply([found(A)]),
        reply([found(A), found(A)], [B, C]),
        reply([found(A)], [A, B, C]),
        reply([], [A, A, B, C]),
        reply([found(A + "/other")], [B, C]),
        reply([found(A, "")], [B, C]),
        reply([found(A, "  ")], [B, C]),
        reply([found(A, True)], [B, C]),
        reply([found(A, truncated=1)], [B, C]),
        reply([found([A])], [B, C]),
        reply([None], [B, C]),
        reply([{**found(A), "instruction": "private"}], [B, C]),
    ],
)
def test_malformed_ambiguous_or_unbound_reply_fails_without_disclosing_payload(bad):
    with pytest.raises(ValueError, match="^Invalid extraction result$") as failure:
        trial(output=bad)
    assert "private" not in str(failure.value)


@pytest.mark.parametrize(
    "changes",
    [
        {"urls": []},
        {"urls": [A, B, A]},
        {"urls": (A, B, C)},
        {"urls": [A, B, None]},
        {"urls": [A, B, ""]},
        {"urls": [A, B, " "]},
        {"urls": [A, B, C * 500]},
        {"urls": [f"{A}/{i}" for i in range(21)]},
        {"tool_id": "tavily#search"},
        {"tool_id": None},
        {"policy_sha256": "0" * 64},
        {"truncated": 0},
        {"admission": None},
        {"admission": {}},
    ],
)
def test_request_and_dispatch_binding_are_exact(changes):
    with pytest.raises(ValueError):
        trial(**changes)


@pytest.mark.parametrize("reason", ["unselected", "unavailable", "revoked", "policy", "denied"])
def test_no_result_for_lost_or_changed_authority(reason):
    admission = inputs()
    if reason == "unselected":
        admission["task"] = {"selected_tools": [], "required_tools": [], "verification_tools": []}
    elif reason == "unavailable":
        admission["current"]["integration_available"] = False
    elif reason == "revoked":
        admission["current"]["revoked_tool_ids"] = ["tavily#extract"]
    elif reason == "policy":
        admission["integration"]["public_web_policy"]["max_output_bytes"] -= 1
        bind_policy(admission)
    else:
        admission["current"]["authorized"] = False
    with pytest.raises(ValueError):
        trial(admission=admission)


def test_caps_apply_to_original_bytes_even_when_the_decoded_result_is_short():
    output = reply([found(A, "📄")]) + b" " * 12
    admission = inputs()
    policy = admission["integration"]["public_web_policy"]
    policy["max_output_bytes"] = len(output)
    bind_policy(admission)
    args = dict(urls=[A], admission=admission, policy_sha256=admission["current"]["policy_sha256"])
    assert trial(output=output, **args).status == "retrieved"
    with pytest.raises(ValueError):
        trial(output=output + b" ", **args)


@pytest.mark.parametrize("tool", ["search", "map", "crawl"])
def test_empty_results_never_mean_coverage(tool):
    data = b'{"results":[]}'
    for truncated in (False, True):
        result = discover(tool, data, truncated=truncated)
        assert result.status == ("partial" if truncated else "empty")
        assert result.sources == () and result.truncated is truncated


def discover(tool, output, **changes):
    admission = inputs()
    args = {
        "admission": admission,
        "tool": tool,
        "tool_id": f"tavily#{tool}",
        "policy_sha256": admission["current"]["policy_sha256"],
        "limit": 2,
        "output": output,
        "truncated": False,
        **changes,
    }
    return assess_discovery(**args)


@pytest.mark.parametrize(
    ("tool", "row", "status"),
    [
        ("search", {"snippet": "unverified", "truncated": False}, "leads"),
        ("map", {}, "leads"),
        ("crawl", {"raw_content": "source", "truncated": False}, "retrieved"),
    ],
)
def test_discovery_preserves_rank_and_distinguishes_leads_from_retrieval(tool, row, status):
    data = json.dumps({"results": [{"url": url, **row} for url in (B, A)]}).encode()
    result = discover(tool, data)
    assert result.tool == tool
    assert result.status == status and not result.truncated
    assert [s.url for s in result.sources] == [B, A]
    assert [s.position for s in result.sources] == [0, 1]
    assert result.sources[0].status == ("lead" if status == "leads" else "retrieved")
    assert result.sources[0].content == row.get("raw_content", row.get("snippet"))
    assert discover(tool, data, truncated=True).status == "partial"
    with pytest.raises(ValueError):
        discover(tool, data, limit=1)


@pytest.mark.parametrize("tool", ["search", "crawl"])
def test_a_single_truncated_item_keeps_the_batch_partial(tool):
    key = "snippet" if tool == "search" else "raw_content"
    data = json.dumps({"results": [{"url": A, key: "cut", "truncated": True}]}).encode()
    result = discover(tool, data)
    assert result.status == "partial" and result.truncated
    assert result.sources[0].status == "truncated"


@pytest.mark.parametrize(
    ("tool", "rows", "changes"),
    [
        ("extract", [], {}),
        ("research", [], {}),
        ("unknown", [], {}),
        ("map", [], {"tool_id": "tavily#search"}),
        ("search", [], {"limit": 6}),
        ("crawl", [], {"limit": 21}),
        ("map", [], {"limit": True}),
        ("crawl", [], {"limit": 0}),
        ("map", [], {"truncated": None}),
        ("search", [], {"policy_sha256": "0" * 64}),
        ("search", [], {"tool_id": ""}),
        ("map", False, {}),
        ("map", [None], {}),
        ("crawl", [{"url": A}], {}),
        ("search", [found(A)], {}),
        ("search", [{"url": A, "snippet": "", "truncated": False}], {}),
        ("search", [{"url": A, "snippet": "ok", "truncated": 0}], {}),
        ("map", [{"url": A}, {"url": A}], {}),
        ("map", [{"url": []}], {}),
        ("map", [{"url": " "}], {}),
        ("map", [{"url": A, "private": "data"}], {}),
        ("map", [{"url": "x" * 131072}], {}),
    ],
)
def test_discovery_rejects_wrong_binding_shape_or_bounds(tool, rows, changes):
    with pytest.raises(ValueError, match="^Invalid discovery result$"):
        discover(tool, json.dumps({"results": rows}).encode(), **changes)


@pytest.mark.parametrize(
    "output",
    [b"[]", b"{}", b'{"results":[],"failed_results":[]}', b'{"results":[],"results":[]}'],
)
def test_discovery_cannot_ignore_mismatched_or_duplicate_fields(output):
    with pytest.raises(ValueError, match="^Invalid discovery result$"):
        discover("map", output)


def test_extract_limit_counts_the_whole_encoded_url_batch():
    admission = inputs()
    policy = admission["integration"]["public_web_policy"]
    policy["max_input_bytes"] = len(json.dumps([A, B], separators=(",", ":")).encode())
    for delta in (0, 1):
        policy["max_input_bytes"] -= delta
        bind_policy(admission)
        args = dict(
            urls=[A, B],
            output=reply([found(A), found(B)]),
            admission=admission,
            policy_sha256=admission["current"]["policy_sha256"],
        )
        if delta:
            with pytest.raises(ValueError):
                trial(**args)
        else:
            assert trial(**args).status == "retrieved"
