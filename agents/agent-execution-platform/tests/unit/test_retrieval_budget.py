"""Trusted-owner input correspondence only. No reservation or service qualification."""

from datetime import timedelta
from hashlib import sha256

import pytest
from tests.unit.test_retrieval_fusion import NOW, TOKENIZER, candidate, rank, select

from ai_support.contracts import canonical_json
from ai_support.knowledge.retrieval_budget import budget_from_receipt
from ai_support.knowledge.retrieval_fusion import RetrievalFusionError, Scope

START = NOW - timedelta(seconds=1)
END = NOW + timedelta(seconds=2)
SCOPE = Scope("tenant", "project")
ADMISSION = {
    "tenant_id": SCOPE.tenant_id,
    "application_project_id": SCOPE.application_project_id,
    "assembly_id": "assembly",
    "scope_id": "scope",
    "run_id": None,
    "owner_id": "owner",
    "deadline_at": END.isoformat(),
    "token_limit": 1500,
    "work_limit": 800,
    "tokenizer_profile_digest": TOKENIZER,
    "authorization_revision": 2,
    "policy_digest": "a" * 64,
    "admitted_at": START.isoformat(),
}
ALLOCATION = {
    "assembly_id": "assembly",
    "allocation_id": "allocation",
    "deadline_at": END.isoformat(),
    "max_tokens": 300,
    "max_work_units": 40,
    "scope_digest": "b" * 64,
    "attempt_ordinal": 1,
}
RECEIPT = {
    "allocation": ALLOCATION,
    "state": "reserved",
    "observed_tokens": 20,
    "observed_work_units": 5,
}


def digest(value):
    return sha256(canonical_json(value)).hexdigest()


def check(admission=ADMISSION, receipt=RECEIPT, **changes):
    values = {
        "scope": SCOPE,
        "admission_digest": digest(ADMISSION),
        "allocation_digest": digest(ALLOCATION),
        "scope_digest": "b" * 64,
        "tokenizer_digest": TOKENIZER,
        "prior_tokens": 30,
        "prior_work_units": 4,
        "refill_used": True,
        "now": NOW,
    }
    return budget_from_receipt(
        admission if isinstance(admission, bytes) else canonical_json(admission),
        receipt if isinstance(receipt, bytes) else canonical_json(receipt),
        **{**values, **changes},
    )


def test_partial_usage_survives_retry_and_reaches_ranker():
    budget = check()
    assert budget.scope == SCOPE
    assert (budget.original_started_at, budget.original_deadline) == (START, END)
    assert (budget.attempt_ordinal, budget.refill_used) == (1, True)
    assert budget.max_work_units == 40 and budget.consumed_work_units == 5
    assert budget.max_tokens == 270
    assert check(prior_tokens=0, prior_work_units=7).max_tokens == 280
    result = rank(
        (candidate("e", lexical=1, admission_digest=digest(ADMISSION)),), selected_budget=budget
    )
    assert result.code == "ranked"
    assert result.effective_token_limit == 270
    assert result.proposed_consumed_work_units == 10
    assert result.qualified_for_runtime is False
    held = check(prior_work_units=36)
    denied = rank(
        (candidate("e", lexical=1, admission_digest=digest(ADMISSION)),), selected_budget=held
    )
    assert denied.code == "unavailable" and denied.proposed_consumed_work_units == 36


@pytest.mark.parametrize("state", ["usage_unknown", "settled", "expired", "revoked", "unknown"])
def test_no_work_or_refund_from_unavailable_receipt(state):
    with pytest.raises(RetrievalFusionError):
        check(receipt={**RECEIPT, "state": state})


@pytest.mark.parametrize(
    "updates",
    [
        {"scope": Scope("other", "project")},
        {"scope": Scope("tenant", "other")},
        {"scope_digest": "a" * 64},
        {"tokenizer_digest": "a" * 64},
        {"prior_tokens": 300},
        {"prior_tokens": -1},
        {"prior_tokens": True},
        {"prior_work_units": 40},
        {"prior_work_units": 1.0},
        {"refill_used": 0},
        {"now": START - timedelta(microseconds=1)},
        {"now": END},
        {"now": NOW.replace(tzinfo=None)},
        {"now": NOW.replace(fold=1)},
    ],
)
def test_explicit_owner_bindings_and_exhaustion(updates):
    with pytest.raises(RetrievalFusionError):
        check(**updates)


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner_id", "foreign"),
        ("run_id", "other"),
        ("scope_id", "other"),
        ("authorization_revision", 3),
        ("token_limit", 1600),
        ("work_limit", 1000),
        ("policy_digest", "b" * 64),
        ("admitted_at", NOW.isoformat()),
    ],
)
def test_assembly_original_cannot_be_swapped(field, value):
    with pytest.raises(RetrievalFusionError):
        check(admission={**ADMISSION, field: value})


@pytest.mark.parametrize(
    "field,value",
    [
        ("allocation_id", "other"),
        ("attempt_ordinal", 2),
        ("max_tokens", 350),
        ("max_work_units", 60),
        ("deadline_at", (END - timedelta(microseconds=1)).isoformat()),
    ],
)
def test_receipt_must_echo_the_issued_allocation(field, value):
    with pytest.raises(RetrievalFusionError):
        check(receipt={**RECEIPT, "allocation": {**ALLOCATION, field: value}})


@pytest.mark.parametrize(
    "updates",
    [
        {"assembly_id": "elsewhere"},
        {"scope_digest": "c" * 64},
        {"max_tokens": 1501},
        {"max_work_units": 801},
        {"deadline_at": (END + timedelta(microseconds=1)).isoformat()},
        {"deadline_at": NOW.isoformat()},
        {"deadline_at": START.isoformat()},
    ],
)
def test_digest_match_does_not_excuse_excess_or_unrelated_work(updates):
    allocation = {**ALLOCATION, **updates}
    with pytest.raises(RetrievalFusionError):
        check(receipt={**RECEIPT, "allocation": allocation}, allocation_digest=digest(allocation))


@pytest.mark.parametrize(
    "updates",
    [
        {"observed_tokens": 300},
        {"observed_work_units": 40},
        {"observed_tokens": 301},
        {"observed_work_units": 41},
        {"extra": True},
    ],
)
def test_counter_and_record_closure(updates):
    with pytest.raises(RetrievalFusionError):
        check(receipt={**RECEIPT, **updates})


def test_tighter_deadline_keeps_original_start():
    end = NOW + timedelta(microseconds=1)
    allocation = {**ALLOCATION, "deadline_at": end.isoformat()}
    budget = check(
        receipt={**RECEIPT, "allocation": allocation}, allocation_digest=digest(allocation)
    )
    assert (budget.original_started_at, budget.original_deadline) == (START, end)


@pytest.mark.parametrize(
    "updates",
    [
        {"admitted_at": (START - timedelta(microseconds=1)).isoformat()},
        {"deadline_at": "2026-01-01T12:00:02.1234569Z"},
        {"deadline_at": "0001-01-01T00:00:00+01:00"},
        {"tokenizer_profile_digest": "a" * 64},
        {"application_project_id": "other"},
    ],
)
def test_admission_must_be_compatible_even_when_pinned(updates):
    admission = {**ADMISSION, **updates}
    with pytest.raises(RetrievalFusionError):
        check(admission=admission, admission_digest=digest(admission))


@pytest.mark.parametrize(
    "source,field,value",
    [
        ("parent", "authorization_revision", 2),
        ("parent", "token_limit", 1500),
        ("parent", "work_limit", 800),
        ("receipt", "observed_tokens", 20),
        ("receipt", "observed_work_units", 5),
        ("receipt", "max_tokens", 300),
        ("receipt", "max_work_units", 40),
        ("receipt", "attempt_ordinal", 1),
    ],
)
def test_original_integer_carriers_before_canonical_digest(source, field, value):
    raw = canonical_json(ADMISSION if source == "parent" else RECEIPT)
    orig = f'"{field}":{value}'.encode()
    assert raw.count(orig) == 1
    for mutation in (orig + b".0", orig + b"," + orig):
        invalid = raw.replace(orig, mutation)
        with pytest.raises(RetrievalFusionError):
            check(**{("admission" if source == "parent" else "receipt"): invalid})


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner_id", "changed"),
        ("authorization_revision", 3),
        ("scope_id", "changed"),
        ("policy_digest", "d" * 64),
    ],
)
def test_new_owner_admission_cannot_reuse_an_old_ranked_context(field, value):
    parent = {**ADMISSION, field: value}
    first = check()
    other = check(admission=parent, admission_digest=digest(parent))
    rows = (candidate("e", lexical=1, admission_digest=digest(ADMISSION)),)
    assert rank(rows, selected_budget=first).code == "ranked"
    assert rank(rows, selected_budget=other).code == "unavailable"
    assert (
        rank(rows, selected_budget=first).context_digest
        != rank(rows, selected_budget=other).context_digest
    )


def test_scope_and_permission_change_are_denied_before_explicit_priority():
    changed = {**ALLOCATION, "scope_digest": "c" * 64}
    parent = {**ADMISSION, "authorization_revision": 3}
    for current in (
        check(
            receipt={**RECEIPT, "allocation": changed},
            scope_digest=changed["scope_digest"],
            allocation_digest=digest(changed),
        ),
        check(admission=parent, admission_digest=digest(parent)),
    ):
        result = rank(
            (candidate("private", lexical=1, admission_digest=digest(ADMISSION)),),
            explicit_ids=("private",),
            selected_budget=current,
        )
        assert result.code == "unavailable" and result.ordered_ids == ()


def test_all_prefixes_using_same_unadmitted_tokenizer_are_still_denied():
    parent = {**ADMISSION, "tokenizer_profile_digest": "d" * 64}
    current = check(
        admission=parent,
        admission_digest=digest(parent),
        tokenizer_digest=parent["tokenizer_profile_digest"],
    )
    result = rank(
        (candidate("e", lexical=1, admission_digest=digest(parent)),), selected_budget=current
    )
    assert result.code == "ranked"
    selection = select(result, (0, 10))
    assert selection.outcome == "unavailable" and selection.limitations == ("tokenizer_mismatch",)
