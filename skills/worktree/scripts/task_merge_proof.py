"""Read-only proof that the current local task head participated in a merged PR."""

import json
from pathlib import Path
import re
import subprocess

from worktree_manager import WorktreeError, _environment, _git


QUERY = """
query($owner:String!, $repo:String!, $branch:String!, $ref:String!) {
  repository(owner:$owner,name:$repo) {
    nameWithOwner
    defaultBranchRef { name target { oid } }
    ref(qualifiedName:$ref) { target { oid } }
    pullRequests(first:2,headRefName:$branch) {
      totalCount nodes { number state mergedAt headRefName headRefOid baseRefName
        headRepository { nameWithOwner } baseRepository { nameWithOwner }
        mergeCommit { oid } }
    }
  }
}
"""


def github(cwd, *args):
    try:
        proc = subprocess.run(
            ["gh", "api", "--hostname", "github.com", *args],
            cwd=cwd,
            env=_environment(cwd),
            capture_output=True,
            timeout=45,
            check=False,
        )
        if proc.returncode:
            raise WorktreeError(
                "GitHub could not verify the merge. Check gh authentication and connectivity."
            )
        return json.loads(proc.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        raise WorktreeError("GitHub merge evidence is unavailable.") from error


def origin_repo(cwd: Path) -> str:
    url = _git(cwd, "remote", "get-url", "--all", "origin")
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?",
        url,
    )
    if not match or any(part in {".", ".."} for part in match[1].split("/")):
        raise WorktreeError(
            "Expected a single github.com origin with an unambiguous owner and repository."
        )
    return match[1]


def oid(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{40}", value):
        raise WorktreeError("GitHub returned incomplete commit identity.")
    return value


def contains(cwd, repo, ancestor, descendant):
    if oid(ancestor) == oid(descendant):
        return True
    result = github(cwd, f"repos/{repo}/compare/{ancestor}...{descendant}?per_page=1")
    return (
        result["status"] == "ahead"
        and result["merge_base_commit"]["sha"] == ancestor
        and result["base_commit"]["sha"] == ancestor
    )


def merged_pull_request(cwd, repo, branch, local_head):
    owner, name = repo.split("/")
    result = github(
        cwd,
        "graphql",
        "-f",
        f"query={QUERY}",
        "-f",
        f"owner={owner}",
        "-f",
        f"repo={name}",
        "-f",
        f"branch={branch}",
        "-f",
        f"ref=refs/heads/{branch}",
    )
    try:
        data = result["data"]["repository"]
        default = data["defaultBranchRef"]
        pulls = data["pullRequests"]
        if (
            result.get("errors")
            or data["nameWithOwner"].lower() != repo.lower()
            or default["name"] == branch
        ):
            raise WorktreeError(
                "Origin identity or default branch is unsafe for deletion."
            )
        if pulls["totalCount"] != 1 or len(pulls["nodes"]) != 1:
            raise WorktreeError(
                "Expected exactly one pull request for this branch on origin."
            )
        pr = pulls["nodes"][0]
        if (
            pr["state"] != "MERGED"
            or not pr["mergedAt"]
            or pr["headRefName"] != branch
            or pr["baseRefName"] != default["name"]
            or any(
                pr[key]["nameWithOwner"].lower() != repo.lower()
                for key in ("headRepository", "baseRepository")
            )
        ):
            raise WorktreeError(
                "The task PR must have merged from this origin branch into its live default."
            )
        head, merge = oid(pr["headRefOid"]), oid(pr["mergeCommit"]["oid"])
        if data["ref"] and data["ref"]["target"]["oid"] != head:
            raise WorktreeError("The remote task branch moved after the PR merged.")
        if not contains(cwd, repo, local_head, head):
            raise WorktreeError("The local tip is outside the final merged PR head.")
        if not contains(cwd, repo, merge, default["target"]["oid"]):
            raise WorktreeError(
                "The PR merge result is outside the current default branch."
            )
        return {
            "pr": pr["number"],
            "pr_head": head,
            "merge": merge,
            "default": default["name"],
        }
    except (KeyError, TypeError, AttributeError) as error:
        raise WorktreeError(
            "GitHub returned incomplete repository or pull request evidence."
        ) from error
