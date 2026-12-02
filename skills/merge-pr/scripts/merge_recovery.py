#!/usr/bin/env python3
"""Explicit historical recovery dispositions; never successful CI evidence."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import quote
import zipfile

from merge_gate import ApiFailure, Blocked, operator_ids, require, trusted_runtime

SCHEMA = "merge-recovery-superseded/v1"
IDENTITY = ("pr", "head", "run_id", "run_attempt")


def owner():
    # Import lazily: the CLI owns this module and remains the single CI verifier.
    import merge_completion

    return merge_completion


def timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(result.tzinfo is not None, "Disposition timestamp requires a timezone")
    return result


def policy_digest(rule):
    return hashlib.sha256(
        json.dumps(rule, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def rule_for(policy, target):
    rules = [
        r
        for r in policy.get("recovery_supersessions", [])
        if r["original"]["pr"] == target["pr"]
    ]
    require(len(rules) <= 1, "Conflicting historical recovery policy")
    if not rules:
        return None
    rule = rules[0]
    require(
        all(rule["original"][k] == target[k] for k in IDENTITY),
        "Historical recovery identity differs from approved policy",
    )
    return rule


def artifact(api, artifact_id, digest=None):
    value = api.api(f"actions/artifacts/{artifact_id}")
    require(
        value["id"] == artifact_id
        and not value["expired"]
        and timestamp(value["expires_at"]) > datetime.now(timezone.utc)
        and bool(re.fullmatch(r"sha256:[0-9a-f]{64}", value["digest"]))
        and (digest is None or value["digest"] == digest),
        "Missing, expired or changed historical recovery evidence",
    )
    return value


def bound_intent(api, policy, identity):
    c = owner()
    intent = c.read_intent(
        api,
        identity["run_id"],
        identity["run_attempt"],
        identity["pr"],
        identity["head"],
        policy,
    )
    require(
        c.merged_result(api, intent) == identity["result_sha"],
        "Historical recovery merge result drift",
    )
    return intent


def producer(api, policy, run_id, attempt):
    run = api.api(f"actions/runs/{run_id}/attempts/{attempt}")
    owner().trusted_run(
        api, run, policy["completion_workflow"], api.repo_info()["default_branch"]
    )
    require(
        run["id"] == run_id and run["run_attempt"] == attempt,
        "Historical recovery producer attempt mismatch",
    )
    return run


def issuer(api, policy, run_id, attempt, *, completed):
    run = producer(api, policy, run_id, attempt)
    allowed = operator_ids()
    require(
        attempt == 1
        and run["event"] == "workflow_dispatch"
        and run["actor"]["id"] in allowed
        and run["triggering_actor"]["id"] in allowed,
        "Supersession requires a fresh allowlisted operator dispatch",
    )
    latest = api.api(f"actions/runs/{run_id}")
    require(latest["run_attempt"] == 1, "Rerun supersession is not authorized")
    if completed:
        require(
            run["status"] == "completed"
            and run["conclusion"] == "success"
            and any(
                j["name"] == "supersede-recovery" and j["conclusion"] == "success"
                for j in api.pages(
                    f"actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs"
                )
            ),
            "Supersession issuer has not completed successfully",
        )
    return run


def evidence(api, policy, rule):
    """Read all original/successor evidence, with no dispatch or Pages writes."""
    c = owner()
    require(
        api.repo_info()["id"] == rule["repository_id"],
        "Recovery repository identity drift",
    )
    old, new = rule["original"], rule["successor"]
    require(
        old["pr"] != new["pr"] and old["result_sha"] != new["result_sha"],
        "Supersession requires a distinct successor",
    )
    original = bound_intent(api, policy, old)
    successor = bound_intent(api, policy, new)
    c.contains(api, old["result_sha"], new["result_sha"])
    for identity in (old, new):
        run = api.api(f"actions/runs/{identity['run_id']}")
        require(
            run["status"] == "completed"
            and run["run_attempt"] == identity["run_attempt"],
            "A merge producer is active or has changed attempt",
        )
    # The shared dispatch lock fences new requests. Already admitted CI must be
    # terminal too. This proves quiescence, not absence of an uncertain POST.
    for workflow in original["ci_workflows"]:
        runs = c.matching_runs(
            api,
            workflow,
            c.correlation(api.repo, old["pr"], old["result_sha"], workflow),
        )
        require(
            all(r["status"] == "completed" for r in runs),
            "Historical result CI is still active",
        )
    require(bool(rule["failed_runs"]), "Missing historical failure evidence")
    for failed in rule["failed_runs"]:
        run = api.api(
            f"actions/runs/{failed['run_id']}/attempts/{failed['run_attempt']}"
        )
        c.trusted_run(api, run, failed["workflow"], original["base"])
        require(
            failed["workflow"] in original["ci_workflows"]
            and run["event"] == "workflow_dispatch"
            and run["actor"]["id"] == c.ACTIONS_BOT_ID
            and run["id"] == failed["run_id"]
            and run["run_attempt"] == failed["run_attempt"]
            and run["status"] == "completed"
            and run["conclusion"] in {"failure", "cancelled", "timed_out"}
            and run["display_title"]
            == c.ci_name(
                c.correlation(
                    api.repo, old["pr"], old["result_sha"], failed["workflow"]
                )
            ),
            "Historical failed attempt identity mismatch",
        )
    journal = rule["uncertain_journal"]
    meta = artifact(api, journal["artifact_id"], journal["digest"])
    run = producer(api, policy, journal["run_id"], journal["run_attempt"])
    latest = api.api(f"actions/runs/{run['id']}")
    require(
        latest["run_attempt"] == run["run_attempt"]
        and latest["status"] == "completed"
        and run["status"] == "completed"
        and meta["workflow_run"]["id"] == run["id"]
        and meta["name"]
        == f"merge-dispatch-{old['pr']}-{old['result_sha']}-{run['id']}-{run['run_attempt']}",
        "Uncertain dispatch producer is active or mismatched",
    )
    value = api.artifact(meta["id"], "dispatch.json")
    require(
        value["schema"] == "merge-dispatch/v1"
        and value["repository"] == api.repo
        and value["pr"] == old["pr"]
        and value["result_sha"] == old["result_sha"]
        and value["run_id"] == run["id"]
        and value["run_attempt"] == run["run_attempt"],
        "Uncertain dispatch journal identity mismatch",
    )
    proof = rule["successor_completion"]
    meta = artifact(api, proof["artifact_id"], proof["digest"])
    run = producer(api, policy, proof["run_id"], proof["run_attempt"])
    require(
        run["status"] == "completed"
        and meta["workflow_run"]["id"] == run["id"]
        and meta["name"]
        == f"merge-complete-{new['pr']}-{new['head']}-{run['id']}-{run['run_attempt']}"
        and any(
            j["name"] == f"verify-pages-{new['pr']}" and j["conclusion"] == "success"
            for j in api.pages(
                f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", "jobs"
            )
        ),
        "Missing authenticated successor completion",
    )
    value = api.artifact(meta["id"], "completion.json")
    require(
        value["schema"] == "merge-completion/v1"
        and value["outcome"] == "complete"
        and value["repository"] == api.repo
        and value["pr"] == new["pr"]
        and value["head"] == new["head"]
        and value["result_sha"] == new["result_sha"]
        and value["run_id"] == run["id"]
        and value["run_attempt"] == run["run_attempt"]
        and value["source_sha"] == run["head_sha"],
        "Successor completion identity mismatch",
    )
    ci = c.verify_or_dispatch(api, successor, policy)
    require(
        ci["outcome"] == "ci-verified" and ci["ci"] == value["ci"],
        "Successor exact-result CI is not verified",
    )
    pages = (
        c.verify_pages(api, successor)
        if policy.get("pages_enabled", False)
        else {"outcome": "not-applicable"}
    )
    require(
        pages["outcome"] in {"pages-verified", "not-applicable"},
        "Successor Pages is not verified",
    )
    intents = [
        a
        for a in api.pages(f"actions/runs/{old['run_id']}/artifacts", "artifacts")
        if a["name"] == f"merge-intent-{old['pr']}-{old['head']}-{old['run_attempt']}"
    ]
    require(len(intents) == 1, "Missing original discovery window")
    return (timestamp(intents[0]["created_at"]) + timedelta(days=30)).isoformat()


def receipt_prefix(rule):
    old = rule["original"]
    return f"merge-superseded-{old['pr']}-{old['result_sha']}-"


def validate_receipt(api, policy, rule, meta, *, completed=True):
    meta = artifact(api, meta["id"], meta["digest"])
    value = api.artifact(meta["id"], "supersession.json")
    require(
        value["schema"] == SCHEMA
        and value["outcome"] == "superseded"
        and value["repository"] == api.repo
        and value["policy"] == rule
        and value["policy_sha256"] == policy_digest(rule)
        and value["uncertain_dispatch_outcome"] == "unknown",
        "Invalid historical supersession receipt",
    )
    run = issuer(
        api, policy, value["run_id"], value["run_attempt"], completed=completed
    )
    require(
        meta["workflow_run"]["id"] == run["id"]
        and value["source_sha"] == run["head_sha"]
        and meta["name"] == f"{receipt_prefix(rule)}{run['id']}-{run['run_attempt']}"
        and timestamp(meta["expires_at"]) >= timestamp(value["discovery_until"]),
        "Supersession provenance or actual retention mismatch",
    )
    # Reauthenticate immutable evidence, not only a producer's assertion. The
    # original uncertainty survives this validation and is never called success.
    require(
        timestamp(value["discovery_until"]) == timestamp(evidence(api, policy, rule)),
        "Original recovery window changed",
    )
    return value


def disposition(api, policy, target, *, initial_issuance=False):
    rule = rule_for(policy, target)
    if rule is None:
        return None
    receipts = [
        a
        for a in api.pages("actions/artifacts", "artifacts")
        if a["name"].startswith(receipt_prefix(rule))
        and owner().producer_matches(
            api,
            api.api(f"actions/runs/{a['workflow_run']['id']}"),
            policy["completion_workflow"],
            api.repo_info()["default_branch"],
        )
    ]
    require(len(receipts) <= 1, "Conflicting historical supersession receipts")
    require(
        receipts or initial_issuance,
        "Approved historical disposition is missing; recovery remains blocked",
    )
    return validate_receipt(api, policy, rule, receipts[0]) if receipts else None


def filter_targets(api, policy, targets, *, retry=False):
    result = []
    for target in targets:
        try:
            value = disposition(api, policy, target)
            if value:
                require(
                    not retry,
                    "Historical recovery is superseded; manual retry is prohibited",
                )
                if os.environ.get("GITHUB_STEP_SUMMARY"):
                    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
                        stream.write(
                            f"PR #{target['pr']}: recovery superseded by PR #{value['policy']['successor']['pr']}; original CI remains unqualified.\n"
                        )
                continue
            result.append(target)
        except ApiFailure:
            raise
        except (Blocked, KeyError, TypeError, ValueError, zipfile.BadZipFile):
            if retry:
                raise
            result.append({**target, "blocked": True})
    return result


def fence(api, policy, intent):
    require(
        disposition(api, policy, intent) is None,
        "Historical recovery is superseded; no dispatch or Pages effects allowed",
    )


def issue(api, policy, event):
    trusted_runtime(api)
    inputs = event.get("inputs") or {}
    require(
        os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and bool(re.fullmatch(r"[1-9][0-9]*", str(inputs.get("supersede_pr", ""))))
        and not any(
            inputs.get(k)
            for k in (
                "retry_run_id",
                "retry_run_attempt",
                "source_run_id",
                "source_run_attempt",
            )
        ),
        "Supersession is a separate explicit manual operation",
    )
    number = int(inputs["supersede_pr"])
    rules = [
        r
        for r in policy.get("recovery_supersessions", [])
        if r["original"]["pr"] == number
    ]
    require(len(rules) == 1, "No unique approved supersession policy for this PR")
    rule = rules[0]
    run = issuer(
        api,
        policy,
        int(os.environ["GITHUB_RUN_ID"]),
        int(os.environ["GITHUB_RUN_ATTEMPT"]),
        completed=False,
    )
    require(
        run["head_sha"] == os.environ["GITHUB_SHA"]
        and run["actor"]["id"] == int(os.environ["GITHUB_ACTOR_ID"]),
        "Supersession runtime identity mismatch",
    )
    require(
        disposition(api, policy, rule["original"], initial_issuance=True) is None,
        "Supersession already recorded; do not issue a duplicate",
    )
    quiescent_completion(api, policy, run["id"])
    until = evidence(api, policy, rule)
    require(
        timestamp(until) > datetime.now(timezone.utc),
        "Historical discovery window is already closed",
    )
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
            stream.write(
                f"artifact_name={receipt_prefix(rule)}{run['id']}-{run['run_attempt']}\n"
            )
    return {
        "schema": SCHEMA,
        "outcome": "superseded",
        "repository": api.repo,
        "policy": rule,
        "policy_sha256": policy_digest(rule),
        "uncertain_dispatch_outcome": "unknown",
        "discovery_until": until,
        "run_id": run["id"],
        "run_attempt": run["run_attempt"],
        "source_sha": run["head_sha"],
    }


def verify_upload(api, policy, filename):
    value = json.loads(Path(filename).read_text())
    quiescent_completion(api, policy, int(os.environ["GITHUB_RUN_ID"]))
    rule = rule_for(policy, value["policy"]["original"])
    require(rule is not None, "Unapproved supersession upload")
    meta = artifact(
        api,
        int(os.environ["SUPERSESSION_ARTIFACT_ID"]),
        os.environ["SUPERSESSION_ARTIFACT_DIGEST"],
    )
    require(
        value["run_id"] == int(os.environ["GITHUB_RUN_ID"])
        and value["run_attempt"] == int(os.environ["GITHUB_RUN_ATTEMPT"])
        and validate_receipt(api, policy, rule, meta, completed=False) == value,
        "Uploaded supersession differs from prepared record",
    )
    return {
        "outcome": "uploaded",
        "artifact_id": meta["id"],
        "digest": meta["digest"],
        "expires_at": meta["expires_at"],
        "activation": "requires successful issuer job",
    }


def quiescent_completion(api, policy, current_run):
    # An old workflow keeps its original helper revision, including queued
    # dispatch/Pages jobs. Drain those writers before activating a new fence.
    # Do not cancel them or infer completion merely from the per-PR lock.
    runs = api.pages(
        f"actions/workflows/{quote(policy['completion_workflow'], safe='')}/runs",
        "workflow_runs",
    )
    require(
        all(r["id"] == current_run or r["status"] == "completed" for r in runs),
        "Prior completion writers are not quiescent; wait for their terminal results",
    )
