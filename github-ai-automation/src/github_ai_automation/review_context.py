"""Read-only supporting evidence. Only closing links can confer issue scope."""

import json
import re

from .contracts import Blocked, digest
from .issue_resolution import collect
from .stages import human_context

THREADS = """query ReviewThreads($owner: String!, $repo: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $repo) { pullRequest(number: $number) {
    reviewDecision
    reviewThreads(first: 100, after: $cursor) {
      nodes { id isResolved isOutdated path comments(first: 1) { nodes { databaseId } } }
      pageInfo { hasNextPage endCursor }
    }
  } }
}"""
REFERENCE = re.compile(
    r"(?<![\w./-])(?:(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/)"
    r"|(?:([\w.-]+/[\w.-]+))?#)([1-9]\d{0,9})\b",
    re.IGNORECASE,
)


def threads(api, number):
    """Root comment IDs join thread status to the separately paginated REST comments."""
    owner, repo = api.repository.split("/")
    result, seen, cursor = [], set(), None
    while len(seen) < 100:
        data = api.graphql(
            THREADS, {"owner": owner, "repo": repo, "number": number, "cursor": cursor}
        )
        pr = data["repository"]["pullRequest"]
        page = pr["reviewThreads"]
        result.extend(page["nodes"])
        if not page["pageInfo"]["hasNextPage"]:
            return {"threads": result, "decision": pr["reviewDecision"]}
        cursor = page["pageInfo"]["endCursor"]
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    raise Blocked("REVIEW_DISCOVERY_INCOMPLETE")


def related(api, number, discussion, closing):
    """Resolve only repository-local numeric issue IDs, never supplied URLs."""
    excluded = {number, *(item["identity"]["number"] for item in closing)}
    refs = set()
    texts = [discussion["title"], discussion["body"]]
    for key in ("comments", "reviews", "review_comments"):
        texts.extend(row["body"] or "" for row in discussion[key])
    for body in texts:
        for url_repo, short_repo, target in REFERENCE.findall(body):
            repository = (url_repo or short_repo or api.repository).casefold()
            if repository != api.repository.casefold() or int(target) not in excluded:
                refs.add((repository, int(target)))
            if len(refs) > 50:
                raise Blocked("RELATED_CONTEXT_TOO_LARGE")
    result = []
    remaining_pages = 100
    remaining_bytes = 700_000
    for repository, target in sorted(refs):
        ref = {"repository": repository, "number": target}
        if repository != api.repository.casefold():
            result.append({**ref, "unavailable": "outside repository"})
            continue
        issue = api.request(f"issues/{target}", absent=True)
        if not issue:
            result.append({**ref, "unavailable": "missing or inaccessible"})
        elif "pull_request" not in issue:
            item = {
                **ref,
                "id": issue["id"],
                "state": issue["state"],
                "title": issue["title"],
                "body": issue.get("body") or "",
                "discussion": [],
            }
            remaining_bytes -= len(json.dumps(item).encode())
            if remaining_bytes < 0 or remaining_pages == 0:
                raise Blocked("RELATED_CONTEXT_TOO_LARGE")
            for page in api.page_chunks(f"issues/{target}/comments", max_pages=remaining_pages):
                remaining_pages -= 1
                for row in page:
                    if row.get("user", {}).get("type") != "User":
                        continue
                    comment = {"id": row["id"], "body": row.get("body"), "actor": row["user"]["id"]}
                    remaining_bytes -= len(json.dumps(comment).encode()) + 2
                    if remaining_bytes < 0:
                        raise Blocked("RELATED_CONTEXT_TOO_LARGE")
                    item["discussion"].append(comment)
            result.append(item)
    return result


def decisions(api, number, pr):
    discussion = human_context(api, number, pr)
    issues = collect(api, number)
    return {
        "rationale_and_discussion": discussion,
        "linked_issues": issues,
        "related_only": related(api, number, discussion, issues),
        "review": threads(api, number),
        "author": pr["user"]["id"],
        "draft": pr["draft"],
        "base_ref": pr["base"]["ref"],
        "head_ref": pr["head"]["ref"],
        "head_repository_id": pr["head"]["repo"]["id"],
    }


def snapshot_review(api, candidate, pr):
    number = candidate.pr_number
    data = decisions(api, number, pr)
    runs = api.pages(f"actions/runs?head_sha={candidate.head_sha}", field="workflow_runs")
    if len(runs) >= 1000:
        raise Blocked("REVIEW_DISCOVERY_INCOMPLETE")
    return {
        **data,
        "decisions_sha256": digest(data),
        "labels": sorted(row["name"] for row in api.pages(f"issues/{number}/labels")),
        "mergeable": pr.get("mergeable"),
        "mergeable_state": pr.get("mergeable_state"),
        "actions_runs": [
            {key: run.get(key) for key in ("id", "name", "status", "conclusion", "head_sha")}
            for run in runs
        ],
        "previous_summaries": [
            row["body"]
            for row in api.pages(f"issues/{number}/comments")
            if row.get("user", {}).get("id") == 41898282
            and row.get("body", "").startswith("<!-- github-ai-automation -->")
        ],
        "external_research_available": False,
    }


def refresh(api, candidate, pr, expected):
    if expected and digest(decisions(api, candidate.pr_number, pr)) != expected:
        raise Blocked("REVIEW_DECISIONS_CHANGED")


def has_objections(evidence):
    review = evidence["review"]
    return review["decision"] == "CHANGES_REQUESTED" or any(
        not thread["isResolved"] for thread in review["threads"]
    )


def check_objections(evidence):
    if has_objections(evidence):
        raise Blocked("HUMAN_REVIEW_OUTSTANDING")


def context_digest(evidence, issues, record, allowed):
    """Source, diff and accepted documents are pinned by the separate Candidate identity."""
    return digest(
        {
            "review": evidence,
            "issues": issues,
            "allowed": sorted(allowed),
            "live_failure": record.get("live_failure"),
            "adoption": record.get("adoption_parent"),
        }
    )
