"""Flat diagnostic handoff over an independent current root ledger snapshot."""

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

import pytest
from tests.unit.test_diagnostic_result import EVIDENCE, ROOT, digest, examples, trial
from tests.unit.test_task_resource_view import NOW, stamp

from ai_support.contracts import canonical_json, strict_json
from ai_support.diagnostic_referral import ChildReceipt, ReferralState, review_referral

CATALOG = (ROOT / "src/ai_support/data/support-agent-skills/catalog.json").read_bytes()
OWNER = "synthetic-example"
QUESTION = "Does CPU scheduling explain the pool wait?"
PIN = "e" * 64


def request(identity="new", domain="compute", question=QUESTION, *, evidence=EVIDENCE):
    docs = examples()
    ref = docs["Diagnostic-result-valid"]["diagnostic"]["referrals"][0]
    ref.update(
        requested_domain=domain,
        question=question,
        evidence_ids=[evidence],
        referral_id=identity + "-ref",
    )
    return {
        "delegation_request_id": identity,
        "role_id": domain + "-troubleshooter",
        "question": question,
        "success_criteria": ["Characterize the exact waiting interval."],
        "evidence_ids": [evidence],
        "denied_scope": ["target mutation"],
        "requested_duration_seconds": 2,
        "requested_cost_microunits": 5,
        "objective_revision": 1,
        "diagnostic_referral": ref,
    }


def prior(
    child="child-a",
    *,
    source=OWNER,
    proposal=None,
    active=False,
    pins=(PIN,),
    result_sha256="a" * 64,
):
    return ChildReceipt(
        child, source, result_sha256, canonical_json(proposal or request(child)), active, pins, 1
    )


def inputs(*, proposal=None, history=(), source_task=OWNER, root_changes=None, **changes):
    owner = examples()["Diagnostic-launch-valid"]
    owner.update(parent_task_id=None, tool_profile_ids=["agent-control", "diagnostics"])
    owner["budget"].update(
        max_cost_microunits=50,
        max_children=6,
        max_parallel_children=3,
        deadline="2026-01-01T00:00:03Z",
    )
    if root_changes:
        root_changes(owner)
    result = trial()["result"]
    req = proposal or request()
    result["diagnostic"]["referrals"] = [deepcopy(req["diagnostic_referral"])]
    result["evidence_ids"] = list(req["evidence_ids"])
    result["binding"]["task_id"] = source_task
    state = ReferralState(
        root_launch_sha256=digest(owner),
        actor_task_id=OWNER,
        root_ledger_id=owner["budget"]["root_ledger_id"],
        cancellation_generation=0,
        remaining_cost_microunits=5,
        allowed_profiles=("diagnostics",),
        catalog_sha256=sha256(CATALOG).hexdigest(),
        source_result_sha256=digest(result),
        history=history,
        decision_evidence={EVIDENCE: PIN},
    )
    return dict(
        launch=canonical_json(owner),
        catalog=CATALOG,
        result=canonical_json(result),
        delegation=canonical_json(req),
        state=replace(state, **changes),
        now=stamp(NOW),
    )


def check(**changes):
    return review_referral(**inputs(**changes))


def test_root_review_is_a_proposal_without_grant_or_reservation():
    values = inputs()
    before = deepcopy(values)
    outcome = review_referral(**values)
    assert outcome.status == "propose" and outcome.parent_task_id == OWNER
    assert outcome.child_task_id is None and not outcome.qualified_for_runtime
    assert outcome.request_sha256 == sha256(values["delegation"]).hexdigest()
    assert QUESTION not in repr(outcome)
    assert values == before


def test_leaf_refers_to_root_for_sibling_instead_of_becoming_parent():
    history = (prior(),)
    req = request(domain="storage")
    result = check(history=history, proposal=req, source_task="child-a")
    assert result.parent_task_id == OWNER
    with pytest.raises(ValueError, match="^Invalid diagnostic referral$"):
        check(history=history, proposal=req, source_task="child-a", actor_task_id="child-a")


def test_identical_retry_reuses_child_even_when_no_spare_money_or_slots():
    values = inputs()
    original = prior(
        proposal=request(), active=True, result_sha256=values["state"].source_result_sha256
    )
    history = (
        original,
        prior("child-b", active=True, proposal=request("b", "storage")),
        prior("child-c", active=True, proposal=request("c", "gpu")),
    )
    retry = check(history=history, remaining_cost_microunits=0)
    assert (retry.status, retry.child_task_id) == ("replay", "child-a")
    with pytest.raises(ValueError, match="Invalid diagnostic referral"):
        check(history=history, proposal={**request(), "requested_cost_microunits": 1})


@pytest.mark.parametrize("case", ["request", "source", "identity"])
def test_conflicting_prior_identity_never_launches_or_replays(case):
    row = prior(proposal=request())
    if case == "request":
        row = replace(row, delegation=canonical_json({**request(), "success_criteria": ["other"]}))
    elif case == "source":
        row = replace(row, source_task_id="unknown")
    else:
        row = replace(row, child_task_id=OWNER)
    with pytest.raises(ValueError, match="Invalid diagnostic referral"):
        check(history=(row,))


def test_new_request_id_or_evidence_alias_cannot_reset_equivalent_work():
    history = (prior(),)
    assert check(history=history).status == "duplicate"
    req = request(evidence="alias")
    assert (
        check(history=history, proposal=req, decision_evidence={"alias": PIN}).status == "duplicate"
    )
    assert (
        check(history=history, proposal=req, decision_evidence={"alias": "f" * 64}).status
        == "propose"
    )


def test_two_reversals_without_new_decisive_observations_end_referrals():
    history = (
        prior(),
        prior("child-b", source="child-a", proposal=request("back", "network", "New question?")),
    )
    req = request(question="More CPU detail?")
    assert check(history=history, source_task="child-b", proposal=req).status == "synthesize"
    req = request(question="More CPU detail?", evidence="new-evidence")
    assert (
        check(
            history=history,
            source_task="child-b",
            proposal=req,
            decision_evidence={"new-evidence": "c" * 64},
        ).status
        == "propose"
    )


@pytest.mark.parametrize(("total", "active"), [(6, 0), (4, 3)])
def test_root_counts_include_closed_and_outstanding_tasks(total, active):
    history = tuple(
        prior(str(i), proposal=request(str(i), "storage", f"Question {i}?"), active=i < active)
        for i in range(total)
    )
    assert check(history=history).status == "capacity"


@pytest.mark.parametrize(
    "change",
    [
        {"source_task": "unrelated"},
        {"actor_task_id": "child-a"},
        {"history": (prior(), prior())},
        {"root_ledger_id": "other"},
        {"cancellation_generation": True},
        {"cancellation_generation": 1},
        {"source_result_sha256": "c" * 64},
        {"root_launch_sha256": "a" * 64},
        {"catalog_sha256": "a" * 64},
        {"decision_evidence": {}},
        {"decision_evidence": {EVIDENCE: "fake"}},
        {"allowed_profiles": ()},
        {"remaining_cost_microunits": True},
        {"remaining_cost_microunits": 51},
        {"root_changes": lambda r: r.update(parent_task_id="other")},
        {"root_changes": lambda r: r.update(root_task_id="other")},
        {"root_changes": lambda r: r.update(tool_profile_ids=["diagnostics"])},
        {"root_changes": lambda r: r["budget"].update(deadline=stamp(NOW))},
        {"history": (prior(active=1),)},
        {"history": (prior(pins=("bad",)),)},
    ],
)
def test_stale_unknown_or_inconsistent_owner_records_refuse(change):
    with pytest.raises(ValueError, match="^Invalid diagnostic referral$"):
        check(**change)


@pytest.mark.parametrize(
    "case",
    [
        "role",
        "question",
        "scope",
        "revision",
        "evidence",
        "criteria",
        "domain",
        "context",
        "admin",
        "same",
    ],
)
def test_delegation_must_retain_exact_referral_and_signed_role_scope(case):
    req = request()
    if case == "domain":
        req["diagnostic_referral"]["requested_domain"] = "gpu"
    elif case == "admin":
        req["diagnostic_referral"]["requested_tool_profile_ids"] = ["agent-control"]
    elif case == "context":
        req["diagnostic_referral"]["context_revision"] = 2
    elif case == "same":
        req = request(domain="network")
    else:
        req.update(
            {
                "role": {"role_id": "code-fixer"},
                "question": {"question": "another"},
                "scope": {"denied_scope": []},
                "revision": {"objective_revision": 2},
                "evidence": {"evidence_ids": []},
                "criteria": {"success_criteria": []},
            }[case]
        )
    with pytest.raises(ValueError, match="Invalid diagnostic referral"):
        check(proposal=req)


def test_remaining_budget_and_absolute_deadline_are_both_binding():
    assert check(remaining_cost_microunits=4).status == "budget"
    values = inputs()
    assert review_referral(**{**values, "now": "2026-01-01T00:00:01Z"}).status == "propose"
    assert review_referral(**{**values, "now": "2026-01-01T00:00:01.0000001Z"}).status == "budget"


@pytest.mark.parametrize(
    "case",
    [
        "role",
        "catalog",
        "profile",
        "launch",
        "grant",
        "route",
        "changed-result",
        "cross-project",
        "missing",
    ],
)
def test_untrusted_payloads_cannot_replace_approved_originals(case):
    values = inputs()
    if case == "catalog":
        values["catalog"] = b"{}"
    elif case == "launch":
        values["launch"] = b"[]"
    elif case in ("role", "profile"):
        catalog = strict_json(values["catalog"])
        role = next(
            item for item in catalog["roles"] if item["role_id"] == "compute-troubleshooter"
        )
        if case == "role":
            role["workspace"] = "writable"
        else:
            role["tool_profiles"] = []
        values["catalog"] = canonical_json(catalog)
        values["state"] = replace(
            values["state"], catalog_sha256=sha256(values["catalog"]).hexdigest()
        )
    elif case == "grant":
        values["state"] = None
    else:
        result = strict_json(values["result"])
        if case == "route":
            result["diagnostic"]["context_id"] = "other"
        elif case == "changed-result":
            result["diagnostic"]["referrals"][0]["next_check"] = "other"
        elif case == "cross-project":
            result["binding"]["application_project_id"] = "another"
        else:
            result["diagnostic"]["referrals"] = []
        values["result"] = canonical_json(result)
        values["state"] = replace(values["state"], source_result_sha256=digest(result))
    with pytest.raises(ValueError, match="^Invalid diagnostic referral$"):
        review_referral(**values)


@pytest.mark.parametrize(
    "case",
    [
        "missing-history-pin",
        "binding",
        "child-epoch",
        "scope-change",
        "unfinished",
        "prior-epoch",
        "missing-control",
        "unsafe-limit",
        "replay-pin",
        "duplicate-referral",
    ],
)
def test_ledger_must_prove_current_origin_and_evidence_even_on_replay(case):
    values = inputs()
    if case == "missing-history-pin":
        values = inputs(history=(prior(pins=()),))
    elif case == "prior-epoch":
        values = inputs(root_changes=lambda root: root["binding"].update(execution_epoch=2))
    elif case in ("binding", "child-epoch", "scope-change", "unfinished", "duplicate-referral"):
        if case == "child-epoch":
            values = inputs(
                source_task="child-a", history=(prior(),), proposal=request(domain="gpu")
            )
        result = strict_json(values["result"])
        if case == "unfinished":
            result["status"] = "interrupted"
        elif case == "scope-change":
            result["binding"]["tenant_id"] = "other"
        elif case == "duplicate-referral":
            copy = deepcopy(result["diagnostic"]["referrals"][0])
            copy["question"] = "another"
            result["diagnostic"]["referrals"].append(copy)
        else:
            result["binding"]["execution_epoch"] = 2
        values.update(
            result=canonical_json(result),
            state=replace(values["state"], source_result_sha256=digest(result)),
        )
    elif case == "replay-pin":
        row = prior(
            proposal=request(), result_sha256=values["state"].source_result_sha256, pins=("f" * 64,)
        )
        values = inputs(history=(row,))
    else:
        catalog = strict_json(CATALOG)
        if case == "missing-control":
            role = next(r for r in catalog["roles"] if r["role_id"] == "network-troubleshooter")
            role["tool_profiles"].remove("agent-control")
        else:
            catalog["limits"]["max_depth"] = True
        values["catalog"] = canonical_json(catalog)
        values["state"] = replace(
            values["state"], catalog_sha256=sha256(values["catalog"]).hexdigest()
        )
    with pytest.raises(ValueError, match="^Invalid diagnostic referral$"):
        review_referral(**values)


def test_replay_compares_each_evidence_id_to_its_recorded_digest():
    req = request()
    req["evidence_ids"].append("second")
    req["diagnostic_referral"]["evidence_ids"].append("second")
    values = inputs(proposal=req, decision_evidence={EVIDENCE: PIN, "second": "b" * 64})
    record = prior(
        proposal=req, pins=(PIN, "b" * 64), result_sha256=values["state"].source_result_sha256
    )
    values["state"] = replace(values["state"], history=(record,))
    assert review_referral(**values).status == "replay"
    swapped = replace(record, evidence_digests=("b" * 64, PIN))
    values["state"] = replace(values["state"], history=(swapped,))
    with pytest.raises(ValueError, match="^Invalid diagnostic referral$"):
        review_referral(**values)


def test_identical_question_without_new_evidence_does_not_bypass_a_root_limit_by_inserting_spaces():
    result = check(
        history=(prior(),), proposal=request(question="  " + QUESTION.replace(" ", "   ") + "  ")
    )
    assert result.status == "duplicate"
