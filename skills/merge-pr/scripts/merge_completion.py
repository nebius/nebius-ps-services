#!/usr/bin/env python3
"""Deterministic receipt recovery, exact-result CI and Pages verification."""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote
import zipfile

import merge_recovery

from merge_gate import (
    ACTIONS_BOT_ID,
    ApiFailure,
    Blocked,
    GitHub,
    INTENT_SCHEMA,
    Pending,
    SHA,
    operator_ids,
    require,
    trusted_runtime,
    source_identity,
    validate_source_identity,
)

CI_SCHEMA = "merge-result-ci/v1"
ROUTE_SCHEMA = "merge-result-route/v1"
FIELDS = (
    "result_sha",
    "merge_pr",
    "broker_run_id",
    "broker_run_attempt",
    "correlation_id",
)


def workflow_path(filename):
    require(
        bool(re.fullmatch(r"[A-Za-z0-9_.-]+\.ya?ml", filename)),
        "Invalid workflow filename",
    )
    return f".github/workflows/{filename}"


def contains(api, ancestor, descendant):
    require(
        bool(SHA.fullmatch(ancestor) and SHA.fullmatch(descendant)),
        "Invalid commit identity",
    )
    require(
        api.api(f"compare/{ancestor}...{descendant}")["status"]
        in {"ahead", "identical"},
        "Commit is not in the required history",
    )


def producer_matches(api, run, filename, default):
    return (
        run["path"] == workflow_path(filename)
        and run["head_branch"] == default
        and run["head_repository"]["full_name"] == api.repo
    )


def trusted_run(api, run, filename, default):
    require(
        producer_matches(api, run, filename, default),
        "Untrusted producer workflow",
    )
    contains(
        api,
        run["head_sha"],
        api.api(f"branches/{quote(default, safe='')}")["commit"]["sha"],
    )


def read_intent(api, run_id, attempt, number, head, policy, *, allowed_ids=None):
    default = api.repo_info()["default_branch"]
    run = api.api(f"actions/runs/{run_id}/attempts/{attempt}")
    trusted_run(api, run, policy["merge_workflow"], default)
    require(
        run["event"] == "workflow_dispatch",
        "Unsupported intent producer event",
    )
    name = f"merge-intent-{number}-{head}-{attempt}"
    artifacts = [
        a
        for a in api.pages(f"actions/runs/{run_id}/artifacts", "artifacts")
        if a["name"] == name
    ]
    require(
        len(artifacts) == 1 and not artifacts[0]["expired"],
        "Missing or expired merge intent; maintainer reconciliation required",
    )
    value = api.artifact(artifacts[0]["id"], "intent.json")
    validate_source_identity(value)
    require(
        value["schema"] == INTENT_SCHEMA
        and value["repository"] == api.repo
        and value["pr"] == number
        and value["head"] == head
        and value["base"] == default
        and value["run_id"] == run_id
        and value["run_attempt"] == attempt
        and value["source_sha"] == run["head_sha"],
        "Merge intent identity mismatch",
    )
    require(
        type(run["actor"]["id"]) is int
        and ((policy.get("automation_required") and run["actor"]["id"] == ACTIONS_BOT_ID
              and isinstance(value.get("automation"), dict)
              and value["automation"].get("candidate", {}).get("head_sha") == head
              and value["automation"].get("candidate", {}).get("pr_number") == number)
             or run["actor"]["id"] in (operator_ids() if allowed_ids is None else allowed_ids))
        and type(value.get("review_id")) is int
        and value["review_id"] > 0,
        "Untrusted operator intent",
    )
    allowed = {w["file"] for w in policy["ci_workflows"]}
    require(
        value["ci_workflows"]
        and len(set(value["ci_workflows"])) == len(value["ci_workflows"])
        and set(value["ci_workflows"]) <= allowed,
        "Intent refers to unsupported CI workflows",
    )
    return value


def merged_result(api, intent):
    validate_source_identity(intent)
    pr = api.api(f"pulls/{intent['pr']}")
    require(
        pr["head"]["sha"] == intent["head"]
        and pr["head"].get("ref") == intent["head_ref"]
        and pr["base"]["repo"]["full_name"] == api.repo
        and pr["base"]["repo"].get("id") == intent["base_repository_id"]
        and pr["base"]["ref"] == intent["base"],
        "Merged PR identity drift",
    )
    if pr["head"].get("repo") is None:
        require(pr["merged"] is True, "Missing unmerged fork repository")
    else:
        require(all(intent.get(k) == v for k, v in source_identity(pr).items()), "Merged source identity drift")
    if not pr["merged"]:
        require(pr["state"] == "open", "PR closed without merging")
        raise Pending("PR has not merged; no completion effects")
    result = api.merged_commit(intent["pr"], intent["head"], intent["base"])
    tip = api.api(f"branches/{quote(intent['base'], safe='')}")["commit"]["sha"]
    contains(api, result, tip)
    return result


def correlation(repo, number, result, workflow):
    return hashlib.sha256(
        json.dumps([repo, number, result, workflow], separators=(",", ":")).encode()
    ).hexdigest()[:32]


def ci_name(corr):
    return f"post-merge-{corr}"


def matching_runs(api, workflow, corr):
    return [
        r
        for r in api.pages(
            f"actions/workflows/{quote(workflow, safe='')}/runs?event=workflow_dispatch",
            "workflow_runs",
        )
        if r["display_title"] == ci_name(corr)
    ]


def validate_ci_run(api, run, intent, result, workflow, policy):
    trusted_run(api, run, workflow, intent["base"])
    corr = correlation(api.repo, intent["pr"], result, workflow)
    require(
        run["event"] == "workflow_dispatch"
        and run["actor"]["id"] == ACTIONS_BOT_ID
        and run["display_title"] == ci_name(corr),
        "Untrusted result CI run",
    )
    if run["status"] != "completed":
        raise Pending("Post-merge CI is pending")
    require(run["conclusion"] == "success", "Post-merge CI failed; publication blocked")
    artifacts = [
        a
        for a in api.pages(f"actions/runs/{run['id']}/artifacts", "artifacts")
        if a["name"] == f"result-ci-{run['id']}-{run['run_attempt']}"
    ]
    require(
        len(artifacts) == 1 and not artifacts[0]["expired"],
        "Missing exact-result CI evidence",
    )
    value = api.artifact(artifacts[0]["id"], "result.json")
    require(
        value["schema"] == CI_SCHEMA
        and value["repository"] == api.repo
        and value["result_sha"] == result
        and value["checkout_sha"] == result
        and value["merge_pr"] == intent["pr"]
        and value["workflow"] == workflow
        and value["run_id"] == run["id"]
        and value["run_attempt"] == run["run_attempt"]
        and value["correlation_id"] == corr,
        "Result CI receipt mismatch",
    )
    original = read_intent(
        api,
        value["broker_run_id"],
        value["broker_run_attempt"],
        intent["pr"],
        intent["head"],
        policy,
    )
    require(workflow in original["ci_workflows"], "CI was not admitted by its producer")
    return {
        "workflow": workflow,
        "run_id": run["id"],
        "run_attempt": run["run_attempt"],
        "result_sha": result,
    }


def retry_request(api, policy, event):
    """Admit one fresh operator request; callbacks never grant retry authority."""
    inputs = event.get("inputs") or {}
    fields = ("retry_run_id", "retry_run_attempt")
    if not any(inputs.get(key) for key in fields):
        return None
    default = trusted_runtime(api)
    require(not any(inputs.get(key) for key in ("source_run_id", "source_run_attempt")),
            "Retry and notification inputs are mutually exclusive")
    require(os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_RUN_ATTEMPT") == "1"
            and int(os.environ.get("GITHUB_ACTOR_ID", "0")) in operator_ids(),
            "Result retry requires a fresh allowlisted operator dispatch")
    producer = api.api(f"actions/runs/{int(os.environ['GITHUB_RUN_ID'])}")
    trusted_run(api, producer, policy["completion_workflow"], default)
    require(producer["event"] == "workflow_dispatch" and producer["run_attempt"] == 1
            and producer["actor"]["id"] in operator_ids()
            and producer.get("triggering_actor", {}).get("id") in operator_ids(),
            "Unauthorized retry producer or rerun")
    run = notification_source(api, {"source_run_id": inputs.get(fields[0]),
                                    "source_run_attempt": inputs.get(fields[1])})
    current = api.api(f"actions/runs/{run['id']}")
    require(current["run_attempt"] == run["run_attempt"]
            and current["status"] == "completed"
            and current["conclusion"] in {"failure", "timed_out", "cancelled", "startup_failure"},
            "Retry source is not the current terminal failed attempt")
    target = route_target(api, policy, current)
    return {**target, "retry": {
        "run_id": current["id"], "run_attempt": current["run_attempt"],
        "run_number": current["run_number"],
        "workflow": current["path"].removeprefix(".github/workflows/"),
        "broker_run_id": target["run_id"], "broker_run_attempt": target["run_attempt"],
    }}


def retry_dispatch_plan(api, intent, policy, retry, result, *, for_dispatch=False):
    require(all(retry[key] == intent[key] for key in ("pr", "head", "run_id", "run_attempt")),
            "Retry target differs from the original merge intent")
    failed = retry["retry"]
    workflow = failed["workflow"]
    require(workflow in intent["ci_workflows"], "Retry workflow is outside the merge intent")
    current = api.api(f"actions/runs/{failed['run_id']}")
    require(current["run_attempt"] == failed["run_attempt"]
            and current["status"] == "completed"
            and current["conclusion"] in {"failure", "timed_out", "cancelled", "startup_failure"},
            "Retry source changed before dispatch")
    require(route_target(api, policy, current) == {k: retry[k] for k in ("pr", "head", "run_id", "run_attempt")},
            "Retry routing changed before dispatch")
    runs = matching_runs(api, workflow, correlation(api.repo, intent["pr"], result, workflow))
    require(any(run["id"] == failed["run_id"] and run["run_attempt"] == failed["run_attempt"] for run in runs),
            "Retry source is not a correlated result run")
    newer = [run for run in runs if (run["run_number"], run["run_attempt"]) >
             (failed["run_number"], failed["run_attempt"])]
    previous = []
    prefix = f"merge-dispatch-{intent['pr']}-{result}-"
    for artifact in api.pages("actions/artifacts", "artifacts"):
        if not artifact["name"].startswith(prefix) or artifact["expired"]:
            continue
        candidate = api.api(f"actions/runs/{artifact['workflow_run']['id']}")
        # Retry authority can only originate from workflow_dispatch. Retain
        # manual journals even if their operator has since been revoked.
        if candidate["event"] != "workflow_dispatch":
            continue
        if not producer_matches(api, candidate, policy["completion_workflow"], intent["base"]):
            continue
        trusted_run(api, candidate, policy["completion_workflow"], intent["base"])
        value = api.artifact(artifact["id"], "dispatch.json")
        if value.get("retry") != failed:
            continue
        producer = api.api(f"actions/runs/{artifact['workflow_run']['id']}/attempts/{value['run_attempt']}")
        trusted_run(api, producer, policy["completion_workflow"], intent["base"])
        require(value["schema"] == "merge-dispatch/v1" and value["repository"] == api.repo
                and value["pr"] == intent["pr"] and value["result_sha"] == result
                and value["run_id"] == producer["id"] and value["run_attempt"] == producer["run_attempt"]
                and producer["event"] == "workflow_dispatch" and producer["actor"]["id"] in operator_ids()
                and artifact["name"] == prefix + f"{producer['id']}-{producer['run_attempt']}",
                "Invalid retry dispatch journal provenance")
        owned = (producer["id"], producer["run_attempt"]) == (
            int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"]))
        if not (for_dispatch and owned):
            previous.append(value)
    if newer:
        require(previous and len(newer) == 1, "Stale retry source or ambiguous replacement")
        require(route_target(api, policy, newer[0]) == {k: retry[k] for k in ("pr", "head", "run_id", "run_attempt")},
                "Replacement routing differs from the original intent")
        return []
    require(not previous, "Previous retry dispatch has an uncertain outcome; reconcile before retry")
    return [workflow]


def request_result_ci(api, intent, result, workflow):
    response = api.api(f"actions/workflows/{quote(workflow, safe='')}/dispatches", "POST", {
        "ref": intent["base"], "inputs": {
            "result_sha": result, "merge_pr": str(intent["pr"]),
            "broker_run_id": str(intent["run_id"]), "broker_run_attempt": str(intent["run_attempt"]),
            "correlation_id": correlation(api.repo, intent["pr"], result, workflow),
        },
    })
    require(type(response.get("workflow_run_id")) is int,
            "Dispatch response is ambiguous; reconcile before retry")
    return {"workflow": workflow, "run_id": response["workflow_run_id"]}


def dispatch_retry(api, intent, policy, retry, journal):
    expected = prepare_dispatch(api, intent, policy, retry=retry, for_dispatch=True)
    artifact_id = int(os.environ.get("DISPATCH_ARTIFACT_ID", "0"))
    require(journal == expected and artifact_id > 0
            and api.artifact(artifact_id, "dispatch.json") == journal,
            "Retry dispatch journal must be uploaded before effects")
    pending = [request_result_ci(api, intent, journal["result_sha"], workflow)
               for workflow in journal["workflows"]]
    return {"outcome": "pending", "pr": intent["pr"], "result_sha": journal["result_sha"], "pending": pending}


def prepare_dispatch(api, intent, policy, *, retry=None, for_dispatch=False):
    result = merged_result(api, intent)
    missing = retry_dispatch_plan(api, intent, policy, retry, result, for_dispatch=for_dispatch) if retry else [
        w for w in intent["ci_workflows"]
        if not matching_runs(api, w, correlation(api.repo, intent["pr"], result, w))
    ]
    if missing and not retry:
        prefix = f"merge-dispatch-{intent['pr']}-{result}-"
        for artifact in api.pages("actions/artifacts", "artifacts"):
            if not artifact["name"].startswith(prefix) or artifact["expired"]:
                continue
            run = api.api(f"actions/runs/{artifact['workflow_run']['id']}")
            if not producer_matches(
                api, run, policy["completion_workflow"], intent["base"]
            ):
                continue
            trusted_run(api, run, policy["completion_workflow"], intent["base"])
            previous = api.artifact(artifact["id"], "dispatch.json")
            require(
                previous["schema"] == "merge-dispatch/v1"
                and previous["repository"] == api.repo
                and previous["pr"] == intent["pr"]
                and previous["result_sha"] == result,
                "Invalid dispatch journal",
            )
            require(
                not set(missing).intersection(previous["workflows"]),
                "Previous dispatch has an uncertain outcome; reconcile its run before retry",
            )
    return {
        "schema": "merge-dispatch/v1",
        "repository": api.repo,
        "pr": intent["pr"],
        "result_sha": result,
        "workflows": missing,
        **({"retry": retry["retry"]} if retry else {}),
        "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
    }


def verify_or_dispatch(api, intent, policy, dispatch=False, journal=None):
    result = merged_result(api, intent)
    evidence, pending = [], []
    for workflow in intent["ci_workflows"]:
        corr = correlation(api.repo, intent["pr"], result, workflow)
        runs = matching_runs(api, workflow, corr)
        if not runs:
            if dispatch:
                require(
                    journal
                    and workflow in journal["workflows"]
                    and journal["repository"] == api.repo
                    and journal["pr"] == intent["pr"]
                    and journal["result_sha"] == result
                    and journal["run_id"] == int(os.environ["GITHUB_RUN_ID"])
                    and journal["run_attempt"] == int(os.environ["GITHUB_RUN_ATTEMPT"]),
                    "Missing current dispatch journal",
                )
                artifact_id = int(os.environ.get("DISPATCH_ARTIFACT_ID", "0"))
                require(
                    artifact_id > 0
                    and api.artifact(artifact_id, "dispatch.json") == journal,
                    "Dispatch journal must be uploaded before effects",
                )
                # A failed/ambiguous response is never blindly retried. A later
                # reconciliation first searches the stable correlation identity.
                pending.append(request_result_ci(api, intent, result, workflow))
            else:
                pending.append({"workflow": workflow})
            continue
        # Never select an older successful attempt over a newer failed attempt.
        run = max(runs, key=lambda r: (r["run_number"], r["run_attempt"]))
        try:
            evidence.append(validate_ci_run(api, run, intent, result, workflow, policy))
        except Pending:
            pending.append({"workflow": workflow, "run_id": run["id"]})
    return {
        "outcome": "pending" if pending else "ci-verified",
        "pr": intent["pr"],
        "head": intent["head"],
        "result_sha": result,
        "ci": evidence,
        "pending": pending,
    }


def prepare_pages(api, intent, policy):
    ci = verify_or_dispatch(api, intent, policy)
    if ci["outcome"] != "ci-verified":
        raise Pending("Exact-result CI must pass before Pages publication")
    if not policy.get("pages_enabled", False):
        return {"request": False, "result_sha": ci["result_sha"]}
    state = verify_pages(api, intent)
    needed = state["outcome"] == "pending" and not state["build_active"]
    if needed:
        prefix = f"merge-pages-{intent['pr']}-{ci['result_sha']}-"
        for artifact in api.pages("actions/artifacts", "artifacts"):
            if not artifact["name"].startswith(prefix) or artifact["expired"]:
                continue
            run = api.api(f"actions/runs/{artifact['workflow_run']['id']}")
            if not producer_matches(
                api, run, policy["completion_workflow"], intent["base"]
            ):
                continue
            trusted_run(api, run, policy["completion_workflow"], intent["base"])
            previous = api.artifact(artifact["id"], "pages.json")
            require(
                previous["schema"] == "merge-pages/v1"
                and previous["repository"] == api.repo
                and previous["pr"] == intent["pr"]
                and previous["result_sha"] == ci["result_sha"],
                "Invalid Pages request journal",
            )
            require(
                not previous["request"],
                "Previous Pages request is uncertain; reconcile its build before retry",
            )
    return {
        "schema": "merge-pages/v1",
        "repository": api.repo,
        "pr": intent["pr"],
        "result_sha": ci["result_sha"],
        "request": needed,
        "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
    }


def verify_pages(api, intent, request=False, journal=None):
    result = merged_result(api, intent)
    site = api.api("pages")
    require(
        site["build_type"] == "legacy"
        and site["source"] == {"branch": intent["base"], "path": "/"},
        "Pages source changed; reconcile publication configuration",
    )
    builds = api.pages("pages/builds")
    for build in builds:
        if build["status"] != "built":
            continue
        comparison = api.api(f"compare/{result}...{build['commit']}")
        if comparison["status"] not in {"ahead", "identical"}:
            continue
        return {
            "outcome": "pages-verified",
            "result_sha": result,
            "build_commit": build["commit"],
            "build_url": build["url"],
        }
    for build in builds:
        if build["status"] == "errored" and api.api(
            f"compare/{result}...{build['commit']}"
        )["status"] in {"ahead", "identical"}:
            raise Blocked(
                "Pages build failed; inspect the build before an explicit retry"
            )
    active = any(b["status"] in {"queued", "building"} for b in builds)
    if request and not active:
        require(
            journal
            and journal["schema"] == "merge-pages/v1"
            and journal["repository"] == api.repo
            and journal["pr"] == intent["pr"]
            and journal["result_sha"] == result
            and journal["request"]
            and journal["run_id"] == int(os.environ["GITHUB_RUN_ID"])
            and journal["run_attempt"] == int(os.environ["GITHUB_RUN_ATTEMPT"]),
            "Missing current Pages request journal",
        )
        artifact_id = int(os.environ.get("PAGES_ARTIFACT_ID", "0"))
        require(
            artifact_id > 0 and api.artifact(artifact_id, "pages.json") == journal,
            "Pages request journal must be uploaded before effects",
        )
        api.api("pages/builds", "POST")
    return {
        "outcome": "pending",
        "reason": "Pages build containing merge result is pending",
        "result_sha": result,
        "build_active": active,
    }


def route_target(api, policy, run):
    """Route a result dispatch from early identity evidence, never success."""
    workflow = run["path"].removeprefix(".github/workflows/")
    require(
        workflow in {w["file"] for w in policy["ci_workflows"]},
        "Unknown routing workflow",
    )
    trusted_run(api, run, workflow, api.repo_info()["default_branch"])
    require(
        run["event"] == "workflow_dispatch" and run["actor"]["id"] == ACTIONS_BOT_ID,
        "Untrusted routing producer",
    )
    name = f"result-route-{run['id']}-{run['run_attempt']}"
    artifacts = [
        a
        for a in api.pages(f"actions/runs/{run['id']}/artifacts", "artifacts")
        if a["name"] == name
    ]
    require(
        len(artifacts) == 1 and not artifacts[0]["expired"],
        "Missing result routing receipt",
    )
    value = api.artifact(artifacts[0]["id"], "route.json")
    require(
        value["schema"] == ROUTE_SCHEMA
        and value["repository"] == api.repo
        and value["workflow"] == workflow
        and value["run_id"] == run["id"]
        and value["run_attempt"] == run["run_attempt"],
        "Invalid result routing identity",
    )
    pr = api.api(f"pulls/{int(value['merge_pr'])}")
    intent = read_intent(
        api,
        value["broker_run_id"],
        value["broker_run_attempt"],
        value["merge_pr"],
        pr["head"]["sha"],
        policy,
    )
    result = merged_result(api, intent)
    corr = correlation(api.repo, intent["pr"], result, workflow)
    require(
        workflow in intent["ci_workflows"]
        and value["result_sha"] == result
        and value["checkout_sha"] == result
        and value["correlation_id"] == corr
        and run["display_title"] == ci_name(corr),
        "Result routing drift",
    )
    return {
        "pr": intent["pr"],
        "head": intent["head"],
        "run_id": intent["run_id"],
        "run_attempt": intent["run_attempt"],
    }


def notification_source(api, values):
    fields = ("source_run_id", "source_run_attempt")
    require(all(re.fullmatch(r"[1-9][0-9]*", str(values.get(k, ""))) for k in fields),
            "Notification requires a positive run ID and attempt together")
    run_id, attempt = (int(values[k]) for k in fields)
    run = api.api(f"actions/runs/{run_id}/attempts/{attempt}")
    require(run.get("id") == run_id and run.get("run_attempt") == attempt
            and run.get("status") == "completed", "Notification source identity drift")
    return run


def notify_result(api, policy, event):
    trusted_runtime(api)
    default = api.repo_info()["default_branch"]
    require(os.environ.get("GITHUB_EVENT_NAME") == "workflow_run"
            and os.environ.get("GITHUB_WORKFLOW_REF") ==
            f"{api.repo}/{workflow_path(policy['status_workflow'])}@refs/heads/{default}",
            "Only the trusted status observer may notify completion")
    source = event["workflow_run"]
    values = {"source_run_id": str(source["id"]),
              "source_run_attempt": str(source["run_attempt"])}
    run = notification_source(api, values)
    route_target(api, policy, run)
    api.api(f"actions/workflows/{quote(policy['completion_workflow'], safe='')}/dispatches",
            "POST", {"ref": default, "inputs": values})
    return {"outcome": "notified", **values}


def targets(api, policy, event):
    return merge_recovery.filter_targets(
        api, policy, recovery_targets(api, policy, event),
        retry=bool((event.get("inputs") or {}).get("retry_run_id")),
    )


def recovery_targets(api, policy, event):
    # Listing/transport failures remain global. Receipt errors are isolated by
    # artifact identity and become failing matrix entries, not successful skips.
    default = api.repo_info()["default_branch"]
    inputs = event.get("inputs") or {}
    require(not inputs.get("supersede_pr"), "Supersession uses a separate issuance job")
    retry = retry_request(api, policy, event)
    if retry:
        return [{k: retry[k] for k in ("pr", "head", "run_id", "run_attempt")}]
    if any(inputs.get(k) for k in ("source_run_id", "source_run_attempt")):
        require(os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch",
                "Notification inputs require workflow_dispatch")
        return [route_target(api, policy, notification_source(api, inputs))]
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_run":
        source = event["workflow_run"]
        run = api.api(
            f"actions/runs/{int(source['id'])}/attempts/{int(source['run_attempt'])}"
        )
        if run["event"] != "workflow_dispatch":
            return []
        if run["path"] != workflow_path(policy["merge_workflow"]):
            if not run.get("display_title", "").startswith("post-merge-"):
                return []
            return [route_target(api, policy, run)]
        trusted_run(api, run, policy["merge_workflow"], default)
        artifacts = api.pages(f"actions/runs/{run['id']}/artifacts", "artifacts")
    else:
        artifacts = api.pages("actions/artifacts", "artifacts")
    completed, blocked, selected = set(), {}, {}
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    for artifact in artifacts:
        match = re.fullmatch(
            r"merge-(intent|complete)-(\d+)-([0-9a-f]{40}(?:[0-9a-f]{24})?)-(\d+)(?:-(\d+))?",
            artifact["name"],
        )
        if not match:
            continue
        kind, number, head = match[1], int(match[2]), match[3]
        key = (number, head)
        producer = artifact["workflow_run"]["id"]
        attempt = int(match[4] if kind == "intent" else match[5] or "0")
        target = {
            "pr": number,
            "head": head,
            "run_id": producer,
            "run_attempt": attempt,
        }
        run = api.api(f"actions/runs/{producer}")
        filename = policy[
            "merge_workflow" if kind == "intent" else "completion_workflow"
        ]
        if (
            not producer_matches(api, run, filename, default)
            or run["status"] != "completed"
        ):
            continue
        if (
            kind == "intent"
            and datetime.fromisoformat(artifact["created_at"].replace("Z", "+00:00"))
            < cutoff
        ):
            continue
        try:
            trusted_run(api, run, filename, default)
            if kind == "complete":
                if artifact["expired"]:
                    continue
                value = api.artifact(artifact["id"], "completion.json")
                require(
                    value["schema"] == "merge-completion/v1"
                    and value["repository"] == api.repo
                    and value["run_id"] == run["id"]
                    and value["source_sha"] == run["head_sha"]
                    and value["pr"] == number
                    and value["head"] == head
                    and value["run_attempt"] == attempt
                    and int(match[4]) == producer,
                    "Invalid terminal completion receipt",
                )
                jobs = api.pages(
                    f"actions/runs/{producer}/attempts/{attempt}/jobs", "jobs"
                )
                if not any(
                    j["name"] == f"verify-pages-{number}"
                    and j["conclusion"] == "success"
                    for j in jobs
                ):
                    continue
                pr = api.api(f"pulls/{number}")
                require(
                    pr["merged"]
                    and pr["head"]["sha"] == head
                    and api.merged_commit(number, head, default) == value["result_sha"],
                    "Terminal completion identity drift",
                )
                completed.add(key)
            else:
                pr = api.api(f"pulls/{number}")
                if not pr["merged"] or pr["head"]["sha"] != head:
                    continue
                intent = read_intent(api, producer, attempt, number, head, policy)
                merged_result(api, intent)
                if key not in selected or (producer, attempt) > (
                    selected[key]["run_id"],
                    selected[key]["run_attempt"],
                ):
                    selected[key] = target
        except ApiFailure:
            raise
        except (Blocked, KeyError, TypeError, ValueError, zipfile.BadZipFile):
            blocked[key] = {**target, "blocked": True}
    result = [v for k, v in selected.items() if k not in completed and k not in blocked]
    result.extend(v for k, v in blocked.items() if k not in completed)
    require(
        len(result) <= 200,
        "Completion matrix capacity exceeded; reconcile older receipts",
    )
    return result


def emit_route(api, policy, event, workflow):
    identity = ci_inputs(api, policy, event, workflow)
    require(
        identity["post_merge"] == "true", "Routing requires validated result inputs"
    )
    values = event["inputs"]
    return {
        "schema": ROUTE_SCHEMA,
        "repository": api.repo,
        "workflow": workflow,
        "result_sha": values["result_sha"],
        "checkout_sha": identity["checkout_sha"],
        "merge_pr": int(values["merge_pr"]),
        "broker_run_id": int(values["broker_run_id"]),
        "broker_run_attempt": int(values["broker_run_attempt"]),
        "correlation_id": values["correlation_id"],
        "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
    }


def ci_inputs(api, policy, event, workflow):
    values = event.get("inputs") or {}
    present = [bool(values.get(k)) for k in FIELDS]
    if not any(present):
        return {"post_merge": "false", "checkout_sha": os.environ["GITHUB_SHA"]}
    require(
        all(present) and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch",
        "Post-merge inputs must be supplied together",
    )
    trusted_runtime(api)
    require(
        int(os.environ["GITHUB_ACTOR_ID"]) == ACTIONS_BOT_ID,
        "Post-merge CI requires Actions dispatch",
    )
    number = int(values["merge_pr"])
    pr = api.api(f"pulls/{number}")
    intent = read_intent(
        api,
        int(values["broker_run_id"]),
        int(values["broker_run_attempt"]),
        number,
        pr["head"]["sha"],
        policy,
    )
    result = merged_result(api, intent)
    require(
        values["result_sha"] == result
        and workflow in intent["ci_workflows"]
        and values["correlation_id"] == correlation(api.repo, number, result, workflow),
        "Invalid post-merge CI target",
    )
    return {"post_merge": "true", "checkout_sha": result}


def ci_checkout(api, policy, event, workflow):
    """Switch a clean CI checkout only after authoritative merge validation."""
    identity = ci_inputs(api, policy, event, workflow)
    require(
        identity["post_merge"] == "true", "Result checkout requires post-merge inputs"
    )
    require(
        Path.cwd().resolve() == Path(os.environ["GITHUB_WORKSPACE"]).resolve(),
        "Result checkout must run at the workspace root",
    )
    result = identity["checkout_sha"]
    # Do not pass the token to Git except as a process-only HTTP header for fetch.
    git_env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"GH_TOKEN", "GITHUB_TOKEN"} and not key.startswith("GIT_CONFIG_")
    }
    git_env["GIT_TERMINAL_PROMPT"] = "0"

    def git(*args, env=None):
        try:
            completed = subprocess.run(
                [
                    "git",
                    "-c",
                    "core.hooksPath=/dev/null",
                    "-c",
                    "credential.helper=",
                    *args,
                ],
                env=git_env if env is None else env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise Blocked(
                f"Validated result checkout failed during {args[0]}"
            ) from None
        require(
            completed.returncode == 0,
            f"Validated result checkout failed during {args[0]}",
        )
        return completed.stdout.strip()

    require(
        git("rev-parse", "HEAD") == os.environ["GITHUB_SHA"],
        "Checkout helper must start from the trusted workflow revision",
    )
    require(
        not git("status", "--porcelain", "--untracked-files=all"),
        "CI workspace is dirty",
    )
    token = os.environ.get("GH_TOKEN", "")
    require(bool(token), "Result checkout requires the read-only Actions token")
    auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    fetch_env = {
        **git_env,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {auth}",
    }
    # The source is the authoritative merged result, never a raw dispatch ref.
    # Preserve full-history checkouts used by SCM versioning; do not add --depth.
    git(
        "fetch",
        "--quiet",
        "--no-tags",
        "--no-recurse-submodules",
        f"https://github.com/{api.repo}.git",
        result,
        env=fetch_env,
    )
    git("checkout", "--quiet", "--detach", result)
    require(git("rev-parse", "HEAD") == result, "Result checkout identity mismatch")
    return identity


def emit_ci_evidence(api, policy, event, workflow, needs, expected):
    identity = ci_inputs(api, policy, event, workflow)
    require(identity["post_merge"] == "true", "No result evidence for ordinary CI")
    require(
        expected
        and all(needs.get(job, {}).get("result") == "success" for job in expected),
        "Push-equivalent CI job did not succeed",
    )
    require(
        all(v.get("result") in {"success", "skipped"} for v in needs.values()),
        "CI contains failed or cancelled jobs",
    )
    values = event["inputs"]
    result = {
        "schema": CI_SCHEMA,
        "repository": api.repo,
        "workflow": workflow,
        "result_sha": values["result_sha"],
        "checkout_sha": identity["checkout_sha"],
        "merge_pr": int(values["merge_pr"]),
        "broker_run_id": int(values["broker_run_id"]),
        "broker_run_attempt": int(values["broker_run_attempt"]),
        "correlation_id": values["correlation_id"],
        "run_id": int(os.environ["GITHUB_RUN_ID"]),
        "run_attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "supersede",
            "verify-supersession",
            "notify-result",
            "targets",
            "prepare-dispatch",
            "prepare-pages",
            "dispatch",
            "verify",
            "pages",
            "ci-inputs",
            "ci-checkout",
            "ci-evidence",
            "ci-route",
        ],
    )
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--policy", default=".github/merge-policy.json")
    parser.add_argument("--pr", type=int)
    parser.add_argument("--head")
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--run-attempt", type=int)
    parser.add_argument("--workflow")
    parser.add_argument("--output")
    parser.add_argument("--dispatch-record")
    parser.add_argument("--pages-record")
    parser.add_argument("--supersession-record")
    parser.add_argument("--request", action="store_true")
    args = parser.parse_args()
    try:
        require(
            not args.request or args.action == "pages",
            "Only the trusted Actions Pages effect accepts --request; verify is read-only",
        )
        api = GitHub(args.repo or "")
        policy = json.loads(Path(args.policy).read_text())
        event = (
            json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
            if os.environ.get("GITHUB_EVENT_PATH")
            else {}
        )
        if args.action in {
            "supersede",
            "verify-supersession",
            "notify-result",
            "targets",
            "prepare-dispatch",
            "prepare-pages",
            "dispatch",
            "pages",
        }:
            trusted_runtime(api)
        if args.action == "supersede":
            result = merge_recovery.issue(api, policy, event)
        elif args.action == "verify-supersession":
            result = merge_recovery.verify_upload(api, policy, args.supersession_record)
        elif args.action == "notify-result":
            result = notify_result(api, policy, event)
        elif args.action == "targets":
            result = targets(api, policy, event)
        elif args.action == "ci-inputs":
            result = ci_inputs(api, policy, event, args.workflow)
            with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
                for key, value in result.items():
                    stream.write(f"{key}={value}\n")
        elif args.action == "ci-route":
            result = emit_route(api, policy, event, args.workflow)
        elif args.action == "ci-evidence":
            result = emit_ci_evidence(
                api,
                policy,
                event,
                args.workflow,
                json.loads(os.environ["CI_NEEDS"]),
                json.loads(os.environ["CI_EXPECTED_JOBS"]),
            )
        elif args.action == "ci-checkout":
            result = ci_checkout(api, policy, event, args.workflow)
        else:
            intent = read_intent(
                api, args.run_id, args.run_attempt, args.pr, args.head, policy
            )
            if args.action in {"prepare-dispatch", "dispatch", "prepare-pages", "pages"}:
                merge_recovery.fence(api, policy, intent)
            if args.action == "prepare-dispatch":
                result = prepare_dispatch(api, intent, policy, retry=retry_request(api, policy, event))
                with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
                    stream.write(f"result_sha={result['result_sha']}\n")
            elif args.action == "prepare-pages":
                result = prepare_pages(api, intent, policy)
                with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
                    stream.write(f"ready=true\nresult_sha={result['result_sha']}\n")
            elif args.action in {"pages", "verify"}:
                # Pages publication never runs before exact-result CI succeeds.
                ci = verify_or_dispatch(api, intent, policy)
                if ci["outcome"] != "ci-verified":
                    raise Pending("Exact-result CI must pass before Pages publication")
                if policy.get("pages_enabled", False):
                    journal = (
                        json.loads(Path(args.pages_record).read_text())
                        if args.pages_record
                        else None
                    )
                    result = verify_pages(
                        api,
                        intent,
                        args.request and bool(journal and journal["request"]),
                        journal,
                    )
                else:
                    result = {
                        "outcome": "not-applicable",
                        "reason": "Pages is not enabled in merge policy",
                    }
                if result["outcome"] in {"pages-verified", "not-applicable"}:
                    result = {
                        "schema": "merge-completion/v1",
                        "repository": api.repo,
                        "outcome": "complete",
                        "pr": intent["pr"],
                        "head": intent["head"],
                        "result_sha": ci["result_sha"],
                        "ci": ci["ci"],
                        "pages": result,
                        "run_id": int(os.environ.get("GITHUB_RUN_ID", "0")),
                        "run_attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", "0")),
                        "source_sha": os.environ.get("GITHUB_SHA", ""),
                    }
                if os.environ.get("GITHUB_OUTPUT"):
                    with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
                        stream.write(
                            "complete="
                            + str(result["outcome"] == "complete").lower()
                            + "\n"
                        )
            elif args.action == "dispatch" and retry_request(api, policy, event):
                result = dispatch_retry(api, intent, policy, retry_request(api, policy, event),
                                        json.loads(Path(args.dispatch_record).read_text()))
            else:
                result = verify_or_dispatch(
                    api,
                    intent,
                    policy,
                    args.action == "dispatch",
                    json.loads(Path(args.dispatch_record).read_text())
                    if args.dispatch_record
                    else None,
                )
        if args.output:
            Path(args.output).write_text(json.dumps(result, sort_keys=True))
        print(json.dumps(result, separators=(",", ":")))
        if args.action in {"verify", "pages"} and result["outcome"] == "pending":
            return 2
        return 0
    except (
        Blocked,
        KeyError,
        ValueError,
        TypeError,
        OSError,
        subprocess.TimeoutExpired,
        zipfile.BadZipFile,
    ) as exc:
        print(
            json.dumps(
                {
                    "outcome": "pending" if isinstance(exc, Pending) else "blocked",
                    "reason": str(exc)
                    if isinstance(exc, Blocked)
                    else "Invalid or unavailable completion evidence",
                }
            )
        )
        return 2 if isinstance(exc, Pending) else 1


if __name__ == "__main__":
    sys.exit(main())
