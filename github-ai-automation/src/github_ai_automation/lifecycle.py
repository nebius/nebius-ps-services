"""PR status projection and narrow, resumable completion obligations."""

from __future__ import annotations

import os
import time
from urllib.parse import quote

from .contracts import Blocked, Candidate, LifecycleAuthority, digest
from .stages import public_text
from .state import acquire

REASONS = {"needs-information", "needs-changes"}
LABELS = {
    "under-review",
    "testing",
    "being-fixed",
    "manual-merge",
    "blocked",
    "closed",
    "merged",
} | REASONS


def disposition(code):
    if code == "MERGED":
        return "merged"
    if code in {"CLOSED", "EXTERNALLY_CLOSED", "ADOPTION_COMPLETE"}:
        return "closed"
    if code in {"QUALIFIED_MERGE_DISABLED", "MANUAL_MERGE"}:
        return "manual-merge"
    if code in {"WAITING_FOR_CI", "CI_REQUIRED", "ASSESSMENT_READY", "MERGE_ELIGIBLE"}:
        return "testing"
    if code in {
        "BASE_SYNC_REQUESTED",
        "PATCH_PREPARED",
        "ADOPTION_PREPARED",
        "ADOPTION_SLICE_PREPARED",
        "LIVE_REMEDIATION_REQUIRED",
        "ADOPTION_WAITING",
    }:
        return "being-fixed"
    if code == "REVIEW_STARTED":
        return "under-review"
    return "blocked"


def reasons(code):
    result = set()
    if code in {
        "REVIEW_CORRECTION_REQUIRED",
        "REVIEW_CORRECTION_AND_CLARIFICATION",
        "CONTRIBUTOR_BASE_UPDATE_REQUIRED",
        "CONTRIBUTOR_RELEASE_FRAGMENT_REQUIRED",
    }:
        result.add("needs-changes")
    if code in {
        "REVIEW_CLARIFICATION_REQUIRED",
        "REVIEW_CORRECTION_AND_CLARIFICATION",
        "CONTRIBUTION_UNCONFIRMED",
        "LIVE_APPLICABILITY_UNCERTAIN",
        "ACCEPTED_CONTRACT_DECISION_REQUIRED",
        "RESEARCH_EVIDENCE_UNAVAILABLE",
    }:
        result.add("needs-information")
    return result


def label(api, number, status, *, secondary=frozenset(), fork=False, guard=lambda: None):
    """Reconcile our labels only. Catalog gaps and partial writes remain visible."""
    if (
        status not in LABELS - REASONS
        or not secondary <= REASONS
        or (secondary and status != "blocked")
    ):
        raise Blocked("DISPOSITION_INVALID")
    endpoint = f"issues/{number}/labels"

    def read():
        return {row["name"] for row in api.pages(endpoint)}

    desired = {status, *secondary}
    if fork:
        desired.add("source:fork")
    initial = read()
    missing = {
        name
        for name in desired - initial
        if not api.request("labels/" + quote(name, safe=""), absent=True)
    }
    available = desired - missing
    if status in missing:
        available -= REASONS
    for name in [status, *sorted(available - {status})]:
        if name in initial or name not in available:
            continue
        guard()
        try:
            api.request(endpoint, method="POST", body={"labels": [name]})
        except Blocked:
            # A lost response is not a reason to submit the same effect twice.
            if name not in read():
                break
        if name not in read():
            break
    observed = read()
    if status in observed or status in missing:
        for stale in sorted((initial & LABELS) - available):
            guard()
            try:
                api.request(endpoint + "/" + quote(stale, safe=""), method="DELETE")
            except Blocked:
                if stale in read():
                    break
    observed = read()
    return {
        "observed": sorted(observed & (LABELS | desired)),
        "missing": sorted(missing),
        # Withheld reasons are not failed writes. A stale reason that could
        # not be removed still needs reconciliation, even without its primary.
        "unverified": sorted((available - observed) | ((observed & LABELS) - available)),
    }


def read_pr(api, candidate):
    pr = api.request(f"pulls/{candidate.pr_number}")
    if pr["id"] != candidate.pr_id or pr["base"]["repo"]["id"] != candidate.repository_id:
        raise Blocked("DISPOSITION_IDENTITY_CHANGED")
    return pr


def withdraw_manual_merge(api, candidate, pr, guard):
    """Withdraw only a previously verified readiness label under current authority."""
    if pr["state"] != "open":
        return
    endpoint = f"issues/{candidate.pr_number}/labels"

    def present():
        return any(row["name"] == "manual-merge" for row in api.pages(endpoint))

    if present():
        guard()
        if read_pr(api, candidate) != pr:
            raise Blocked("PR_SNAPSHOT_CHANGED")
        api.request(endpoint + "/manual-merge", method="DELETE")
        if present():
            raise Blocked("DISPOSITION_NOT_VERIFIED")


def publish(
    api,
    candidate,
    code,
    detail="",
    *,
    expected_state="open",
    guard=lambda: None,
    decisions_sha256=None,
):
    from .review_context import refresh

    def verify():
        guard()
        pr = read_pr(api, candidate)
        if pr["state"] != expected_state or pr["head"]["sha"] != candidate.head_sha:
            raise Blocked("PR_SNAPSHOT_CHANGED")
        if expected_state == "open" and (
            pr.get("draft") or pr["base"]["sha"] != candidate.base_sha
        ):
            raise Blocked("PR_SNAPSHOT_CHANGED")
        if (code == "MERGED") != bool(pr.get("merged")) or (
            (disposition(code) in {"merged", "closed"}) != (expected_state == "closed")
        ):
            raise Blocked("DISPOSITION_STATE_MISMATCH")
        return pr

    pr = verify()
    if expected_state == "open":
        refresh(api, candidate, pr, decisions_sha256)
    status = disposition(code)
    result = label(
        api, candidate.pr_number, status, secondary=reasons(code), fork=candidate.fork, guard=verify
    )
    if status == "manual-merge":
        detail = "Accepted for manual merge. " + (
            detail or "Mandatory checks passed. Maintainer action is required."
        )
    notices = []
    for field, title in (
        ("missing", "Missing catalog labels"),
        ("unverified", "Unverified label changes"),
    ):
        if result[field]:
            notices.append(title + ": " + ", ".join(result[field]))
    if notices:
        detail = "\n".join(
            [
                *notices,
                "Observed workflow labels: " + (", ".join(result["observed"]) or "none"),
                detail,
            ]
        )

    def before_comment():
        current = verify()
        if expected_state == "open":
            refresh(api, candidate, current, decisions_sha256)
        verify()

    try:
        api.comment(candidate.pr_number, code, detail=public_text(detail), guard=before_comment)
        verify()
    except Blocked as exc:
        if (
            exc.code in {"REVIEW_DECISIONS_CHANGED", "PR_SNAPSHOT_CHANGED"}
            and status == "manual-merge"
            and status in result["observed"]
        ):
            withdraw_manual_merge(api, candidate, read_pr(api, candidate), guard)
        raise
    return result


def record_completion(store, lease, candidate, operation, outcome):
    if "label" not in operation.get("capabilities", []):
        return
    key = candidate.key + "/completions/" + operation["id"]
    prior, revision = store.read(key)
    if prior:
        if prior["candidate"] != candidate.model_dump():
            raise Blocked("COMPLETION_IDENTITY_CHANGED")
        if prior["outcome"] != outcome:
            if outcome not in {"MERGED", "CLOSED", "ADOPTION_COMPLETE", "EXTERNALLY_CLOSED"}:
                raise Blocked("COMPLETION_IDENTITY_CHANGED")
            lease.assert_owned()
            store.put(
                key,
                {
                    **prior,
                    "previous_outcome": prior["outcome"],
                    "outcome": outcome,
                    "detail": "",
                    "status": "pending",
                },
                revision,
            )
        return
    lease.assert_owned()
    store.put(
        key,
        {
            "schema": "pr-completion/v1",
            "authority": LifecycleAuthority(
                origin=operation["origin"],
                operation=operation["operation"],
                request_id=operation["id"],
                rollout_generation=operation["rollout_generation"],
            ).model_dump(),
            "candidate": candidate.model_dump(),
            "request_id": operation["id"],
            "outcome": outcome,
            "operation": operation["operation"],
            "capabilities": operation["capabilities"],
            "rollout_generation": operation["rollout_generation"],
            "detail": operation.get("detail", ""),
            "review_decisions_sha256": operation.get("review_decisions_sha256"),
            "status": "pending",
            "created_at": int(time.time()),
            "issues": operation.get("issue_evidence"),
            "adoption": operation.get("adoption_parent"),
            "observations": {},
            "initial_labels": operation.get("label_observation") or {},
        },
        revision,
    )


def reconcile(api, store, key, *, env=os.environ):
    value, _ = store.read(key)
    if not value or value.get("schema") != "pr-completion/v1":
        raise Blocked("COMPLETION_INVALID")
    candidate = Candidate.model_validate(value["candidate"])
    authority = LifecycleAuthority.model_validate(value["authority"])
    if (authority.request_id, authority.operation, authority.rollout_generation) != (
        value["request_id"],
        value["operation"],
        value["rollout_generation"],
    ):
        raise Blocked("COMPLETION_AUTHORITY_CHANGED")
    if key != candidate.key + "/completions/" + value["request_id"]:
        raise Blocked("COMPLETION_IDENTITY_CHANGED")
    if value["status"] in {"complete", "superseded", "needs_reassessment"}:
        return value
    if env.get("AI_AUTOMATION_PR_REVIEW", "disabled") == "disabled":
        raise Blocked("AUTOMATION_DISABLED")
    from .rollout import current

    if current(store, candidate.repository_id).generation != value["rollout_generation"]:
        raise Blocked("COMPLETION_POLICY_CHANGED")
    from .controller import Heartbeat

    lease = acquire(store, candidate.key + "/lock")
    heartbeat = Heartbeat(lease)
    heartbeat.__enter__()
    try:
        value, revision = store.read(key)
        pr = api.request(f"pulls/{candidate.pr_number}")
        if pr["id"] != candidate.pr_id or pr["base"]["repo"]["id"] != candidate.repository_id:
            raise Blocked("COMPLETION_IDENTITY_CHANGED")
        terminal = value["outcome"] in {
            "MERGED",
            "CLOSED",
            "EXTERNALLY_CLOSED",
            "ADOPTION_COMPLETE",
        }
        operation, _ = store.read(candidate.key + "/operation")
        if operation and operation["id"] != value["request_id"]:
            raise Blocked("COMPLETION_SUPERSEDED")

        def authorize(*capabilities):
            # Completion outlives execution, but never its retained authority,
            # current policy or the exact canary permit for the effect.
            from .requests import capabilities as current_capabilities
            from .rollout import pr_scope

            lease.assert_owned()
            operation, _ = store.read(candidate.key + "/operation")
            if not operation or operation["id"] != value["request_id"]:
                raise Blocked("COMPLETION_SUPERSEDED")
            if operation["operation"] != value["operation"]:
                raise Blocked("COMPLETION_AUTHORITY_CHANGED")
            allowed = (
                set(value["capabilities"])
                & set(operation["capabilities"])
                & set(current_capabilities(candidate, value["operation"], env))
            )
            for capability in capabilities:
                if capability not in allowed:
                    raise Blocked("COMPLETION_CAPABILITY_DENIED")
                pr_scope(
                    store, candidate, generation=value["rollout_generation"], capability=capability
                )
            lease.assert_owned()

        def supersede(reason):
            if observed_manual_merge(value):
                withdraw_manual_merge(api, candidate, pr, lambda: authorize("label"))
            value.update(status="superseded", reason=reason)
            lease.assert_owned()
            store.put(key, value, revision)
            return value

        changed = stale_reason(api, value, candidate, pr)
        if (terminal and pr["state"] != "closed") or changed:
            return supersede(changed or "PR_SNAPSHOT_CHANGED")
        if value["status"] == "waiting_terminal" and pr["state"] == "open":
            return value
        code = (
            "MERGED"
            if pr.get("merged")
            else "EXTERNALLY_CLOSED"
            if pr["state"] == "closed"
            else value["outcome"]
        )
        try:
            observation = publish(
                api,
                candidate,
                code,
                value["detail"] if code == value["outcome"] else "",
                decisions_sha256=value.get("review_decisions_sha256"),
                expected_state=pr["state"],
                guard=lambda: authorize("label", "comment"),
            )
        except Blocked as exc:
            # Pending publication already checks the frozen discussion. A
            # changed decision requires fresh assessment, not another retry.
            if exc.code != "REVIEW_DECISIONS_CHANGED":
                raise
            return supersede(exc.code)
        value["observations"]["labels"] = observation
        value["observations"]["label"] = (
            disposition(code) if disposition(code) in observation["observed"] else None
        )
        if value["issues"] and value["operation"] == "process":
            if env.get("AI_AUTOMATION_PR_REVIEW") not in {"repair", "merge"}:
                raise Blocked("COMPLETION_ISSUE_AUTHORITY_RESTRICTED")
            from .issue_resolution import complete_issues

            value["observations"]["issues"] = complete_issues(
                api, store, lease, key, candidate, pr, value["issues"], authorize=authorize
            )
        if value.get("adoption") and pr.get("merged"):
            from .adoption import merged_replacement

            merged_replacement(api, store, value["adoption"], candidate, pr)
        unresolved_completion = any(
            row.get("outcome") == "reassessment_required"
            for row in value["observations"].get("issues", [])
        )
        value.update(
            status="needs_reassessment"
            if unresolved_completion
            else "pending"
            if observation["unverified"]
            else "complete"
            if pr["state"] == "closed"
            else "waiting_terminal",
            observation_sha256=digest(value["observations"]),
        )
        lease.assert_owned()
        store.put(key, value, revision)
        return value
    finally:
        heartbeat.__exit__(None, None, None)
        lease.release()


def observed_manual_merge(value):
    # A verified label may already be visible while other effects are pending.
    return value["observations"].get("label") == "manual-merge" or "manual-merge" in value.get(
        "initial_labels", {}
    ).get("observed", [])


def stale_reason(api, value, candidate, pr):
    # A merge can advance the base. Terminal truth is read directly from GitHub.
    if pr["head"]["sha"] != candidate.head_sha:
        return "PR_SNAPSHOT_CHANGED"
    if pr["state"] != "open":
        return None
    if pr["base"]["sha"] != candidate.base_sha or pr.get("draft"):
        return "PR_SNAPSHOT_CHANGED"
    if value["status"] == "waiting_terminal" and observed_manual_merge(value):
        from .review_context import refresh

        try:
            refresh(api, candidate, pr, value.get("review_decisions_sha256"))
        except Blocked as exc:
            if exc.code != "REVIEW_DECISIONS_CHANGED":
                raise
            return exc.code
    return None


def reconcile_all(api, store, *, dispatch=False):
    repo = api.request("")
    count = 0
    for key in store.scan(f"repositories/{repo['id']}/prs"):
        if "/completions/" not in key or "/issues/" in key:
            continue
        value, _ = store.read(key)
        if (
            not value
            or value.get("schema") != "pr-completion/v1"
            or value["status"] not in {"pending", "waiting_terminal"}
        ):
            continue
        if value["status"] == "waiting_terminal":
            candidate = Candidate.model_validate(value["candidate"])
            pr = api.request(f"pulls/{candidate.pr_number}")
            try:
                if pr["state"] == "open" and not stale_reason(api, value, candidate, pr):
                    continue
            except Blocked:
                # Leave this record pending without starving independent completions.
                continue
        if dispatch:
            api.dispatch("github-ai-continuation.yml", {"completion": key})
        else:
            try:
                reconcile(api, store, key)
            except Blocked:
                continue
        count += 1
    return count
