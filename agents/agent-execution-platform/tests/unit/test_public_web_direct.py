"""Synthetic C-24 owner inputs with no remote calls, grants or hold acquisition."""

import hashlib
from copy import deepcopy
from dataclasses import replace

import pytest
from tests.unit.test_public_web_reservation import trial
from tests.unit.test_public_web_results import A, B, C, found, reply
from tests.unit.test_public_web_routing import NEED, SCOPE

from ai_support.contracts import canonical_json
from ai_support.public_web_direct import assess_direct_read, prepare_direct_read
from ai_support.public_web_research import PublicRelease

QUESTION = "What is the public format?"
SEARCH = {"query": QUESTION, "limit": 2, "depth": "basic", "domains": ["docs.example.com"]}
EXTRACT = {"urls": [B, A], "depth": "advanced"}
LEADS = canonical_json({"results": [{"url": A, "snippet": "untrusted", "truncated": False}]})


def digest(value):
    return hashlib.sha256(value).hexdigest()


def target(value):
    return digest(value.encode())


def direct(tool="extract", data=None):
    values = trial(tool)
    for key in ("tool", "policy_sha256", "tool_id"):
        del values[key]
    del values["reservation"]["request_digest"]
    values["need"] = replace(
        NEED,
        query_sha256=target(QUESTION),
        urls_sha256=(target(B), target(C), target(A)) if tool == "extract" else (),
        attempted=(target(C),),
    )
    data = data if data is not None else (EXTRACT if tool == "extract" else SEARCH)
    values["arguments"] = canonical_json(data)
    values["release"] = PublicRelease(
        "release",
        True,
        SCOPE.digest(),
        digest(values["arguments"]),
        values["admission"]["current"]["policy_sha256"],
        "2026-10-22T12:01:00Z",
    )
    return values


def read(tool="extract", **changes):
    values = direct(tool)
    dispatch = prepare_direct_read(**values)
    return {
        **{k: values[k] for k in ("admission", "arguments", "release", "need")},
        "dispatch": dispatch,
        "response_to": dispatch["request_digest"],
        "output": reply([found(A)], [B]) if tool == "extract" else LEADS,
        "truncated": False,
        **changes,
    }


@pytest.mark.parametrize(
    ("tool", "cost", "status", "urls"),
    [("search", 16000, "leads", [A]), ("extract", 64000, "partial", [B, A])],
)
def test_route_to_bound_quote_to_original_order(tool, cost, status, urls):
    values = direct(tool)
    before = deepcopy(values)
    quote = prepare_direct_read(**values)
    assert quote["amounts"]["cost_microunits"] == cost
    assert len(quote["request_digest"]) == 64 and quote["request_id"] == "request"
    assert values == before
    assert A not in repr(quote) and QUESTION not in repr(quote)
    args = read(tool)
    copy = deepcopy(args)
    batch = assess_direct_read(**args)
    assert batch.status == status
    assert [s.url for s in batch.sources] == urls
    assert args == copy


@pytest.mark.parametrize(
    "key,value",
    [
        ("authorized", 1),
        ("authorized", False),
        ("scope_sha256", "f" * 64),
        ("policy_sha256", "f" * 64),
        ("release_id", " "),
        ("arguments_sha256", "f" * 64),
        ("expires_at", "2026-10-22T12:00:59.999999Z"),
    ],
)
def test_current_disclosure_must_cover_exact_input_through_deadline(key, value):
    values = direct()
    values["release"] = replace(values["release"], **{key: value})
    with pytest.raises(ValueError, match="^Invalid direct read$"):
        prepare_direct_read(**values)


@pytest.mark.parametrize(
    "change",
    [
        {"query": "other"},
        {"query": True},
        {"limit": True},
        {"limit": 6},
        {"limit": 0},
        {"domains": []},
        {"domains": ["docs.example.com", "docs.example.com"]},
        {"domains": ["other.example.com"]},
        {"domains": [None]},
        {"domains": "docs.example.com"},
        {"depth": "unknown"},
        {"depth": None},
        {"url": A},
        {"extra": 1},
    ],
)
def test_search_cannot_widen_public_release_or_approved_tool(change):
    with pytest.raises(ValueError, match="^Invalid direct read$"):
        prepare_direct_read(**direct("search", {**SEARCH, **change}))


@pytest.mark.parametrize(
    "change",
    [
        {"urls": [A, B]},
        {"urls": [B, C, A]},
        {"urls": [B]},
        {"urls": "urls"},
        {"urls": [None]},
        {"urls": [B, B]},
        {"urls": []},
        {"depth": "fast"},
        {"limit": 1},
    ],
)
def test_only_exact_post_deduplication_batch_is_eligible(change):
    with pytest.raises(ValueError, match="^Invalid direct read$"):
        prepare_direct_read(**direct(data={**EXTRACT, **change}))


@pytest.mark.parametrize(
    "url",
    [
        "http://docs.example.com/",
        "https://docs.example.com:8443/",
        "https://docs.example.com@other.example.com/",
        "https://docs.example.com.evil.invalid/",
        "https://other.example.com/",
        "https://docs.example.com\\x",
        A + "\n",
        A + "#credentials",
        "https://127.0.0.1/",
    ],
)
def test_even_matching_release_and_targets_do_not_override_source_controls(url):
    values = direct(data={**EXTRACT, "urls": [url]})
    values["need"] = replace(NEED, urls_sha256=(target(url),))
    with pytest.raises(ValueError, match="^Invalid direct read$"):
        prepare_direct_read(**values)
    out = canonical_json({"results": [{"url": url, "snippet": "untrusted", "truncated": False}]})
    with pytest.raises(ValueError, match="^Invalid direct result$"):
        assess_direct_read(**read("search", output=out))


@pytest.mark.parametrize(
    "bad", [None, b"{", b"[]", b" " * 5000, b'{"depth":"basic","depth":"advanced"}']
)
def test_bad_original_input(bad):
    args = direct()
    args["arguments"] = bad
    if type(bad) is bytes:
        args["release"] = replace(args["release"], arguments_sha256=digest(bad))
    with pytest.raises(ValueError, match="^Invalid direct read$"):
        prepare_direct_read(**args)


@pytest.mark.parametrize(
    "change",
    [
        {"task_calls": 8},
        {"tenant_in_flight": 2},
        {"release": None},
        {"reservation": None},
        {"reservation": {"request_digest": "f" * 64}},
        {"need": replace(NEED, local="pending")},
        {"need": replace(NEED, local="sufficient")},
        {"need": replace(NEED, attempted=(NEED.query_sha256,))},
    ],
)
def test_reuses_current_routing_and_accounting(change):
    with pytest.raises(ValueError, match="^Invalid direct read$"):
        prepare_direct_read(**{**direct(), **change})


@pytest.mark.parametrize(
    "change",
    [
        "tool",
        "release",
        "revoke",
        "attempt",
        "response",
        "deadline",
        "now",
        "cost",
        "depth",
        "version",
        "reason",
        "content",
        "scope",
        "amounts",
        "missing",
        "digest",
    ],
)
def test_never_reattribute_or_accept_stale_result(change):
    values = read()
    dispatch = values["dispatch"]
    if change == "tool":
        values["admission"]["tools"][0]["name"] = "changed"
        values["admission"]["integration"]["allowed_read_tools"].append("changed")
    elif change == "release":
        values["release"] = replace(values["release"], release_id="replacement")
    elif change == "revoke":
        values["admission"]["current"]["revoked_tool_ids"] = ["tavily#extract"]
    elif change == "attempt":
        dispatch["request_id"] = "other"
    elif change == "response":
        values["response_to"] = "a" * 64
    elif change == "deadline":
        dispatch["deadline"] = "2026-10-22T12:00:20Z"
    elif change == "now":
        values["admission"]["now"] = dispatch["deadline"]
    elif change == "cost":
        dispatch["amounts"]["cost_microunits"] -= 1
    elif change == "depth":
        args = direct(data={**EXTRACT, "depth": "basic"})
        values.update(arguments=args["arguments"], release=args["release"])
    elif change == "version":
        values["need"] = replace(values["need"], version="matched")
    elif change == "reason":
        values["need"] = replace(values["need"], vendor="failed")
    elif change == "content":
        values["output"] = LEADS
    elif change == "scope":
        values["need"] = replace(values["need"], scope=replace(SCOPE, tenant_id="other"))
    elif change == "amounts":
        dispatch["amounts"]["tool_calls"] = True
    elif change == "missing":
        values["dispatch"] = None
    else:
        dispatch["request_digest"] = "f" * 64
        values["response_to"] = dispatch["request_digest"]
    with pytest.raises(ValueError, match="^Invalid direct result$"):
        assess_direct_read(**values)


@pytest.mark.parametrize("tool", ["search", "extract"])
@pytest.mark.parametrize(
    "domain",
    [
        "127.0.0.1",
        "localhost",
        "test.localhost",
        "169.254.169.254",
        "2130706433",
        "host.local",
        "0x7f000001",
    ],
)
def test_local_or_numeric_destinations_do_not_become_public_by_being_listed(tool, domain):
    from tests.unit.test_public_web_admission_oracle import bind_policy

    url = "https://" + domain + "/a"
    data = {**SEARCH, "domains": [domain]} if tool == "search" else {**EXTRACT, "urls": [url]}
    values = direct(tool, data)
    if tool == "extract":
        values["need"] = replace(NEED, urls_sha256=(target(url),))
    owner = values["admission"]
    owner["integration"]["public_web_policy"]["domain_allowlist"].append(domain)
    owner["integration"]["source_allowlist"].append(domain)
    bind_policy(owner)
    values["release"] = replace(values["release"], policy_sha256=owner["current"]["policy_sha256"])
    with pytest.raises(ValueError, match="^Invalid direct read$"):
        prepare_direct_read(**values)
