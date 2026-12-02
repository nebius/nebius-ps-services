"""Seal a reviewed support-source repair under an existing workflow coordinator.

This owner never interprets user intent. The coordinator must establish existing
repair/commit authority and identify its accepted constraint before invocation.
No root-turn receipt is synthesized and no product execution is advanced.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import sys

from workflow_state import WorkflowError, digest, lock, read, write
import workflow_objectives as objectives
import workflow_projects as projects

_SPEC_SCRIPTS = Path(__file__).resolve().parents[2] / "maintain-project-specs/scripts"
if str(_SPEC_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SPEC_SCRIPTS))


def reject(message):
    raise WorkflowError("SUPPORT_REPAIR_BLOCKED", message)


def _quiescent(run_dir):
    from workflow_resources import require_released
    from workflow_deferred_writers import repair_quiescence
    repair_quiescence(run_dir)
    require_released(run_dir)
    from workflow_author_operations import guard_mutation
    guard_mutation(run_dir, "helpers")


def _source_catalog(run_dir=None):
    """Only the installed Worktree owner's recorded local source is eligible."""
    if run_dir is not None:
        from workflow_runtime import binding
        binding(run_dir)
        source = read(run_dir / "runtime/provenance.json")
        if source.get("repair_eligible") is not True:
            reject("support repair requires an authenticated local source owner")
        catalog = Path(source["catalog"])
        from workflow_objectives import _git
        if (_git(catalog, "rev-parse", "--path-format=absolute", "--git-common-dir") != source["common"]):
            reject("repair source repository identity changed")
        return catalog
    from project_specs_lib.source_bundle import read_source
    installed = Path(__file__).resolve().parents[1]
    marker = read_source(installed, ".install-source-id", limit=4096).decode().strip()
    if not marker.startswith("local:"):
        reject("support repair requires a provenance-bound local source")
    source = Path(marker.removeprefix("local:"))
    if not source.is_absolute() or source != source.resolve() or source.name != "worktree":
        reject("support repair source provenance is invalid")
    read_source(source, "SKILL.md")
    return source.parent


def _transaction_owner():
    scripts = Path(__file__).resolve().parents[2] / "commit/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import commit_transaction
    return commit_transaction


def _changed(tx, repo, base):
    result = set()
    for arguments in (("diff", "--name-only", "--no-renames", "-z", base),
                      ("ls-files", "--others", "--exclude-standard", "-z")):
        result.update(filter(None, tx._run_git(repo, arguments).stdout.decode().split("\0")))
    return result


def seal(run_dir, session, candidate, *, hq_generation=None):
    """One exact commit; replay recovers only its journaled clean direct child."""
    from project_specs_lib.source_bundle import read_source, relative_path

    expected = {"schema", "operation_id", "objective_sha256", "authority", "source_head",
                "source_branch", "files", "review", "message"}
    if (not isinstance(candidate, dict) or set(candidate) != expected
            or candidate["schema"] != "workflow/support-repair-candidate-v1"
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", str(candidate["operation_id"]))
            or not isinstance(candidate["message"], str) or not candidate["message"].strip()
            or len(candidate["message"]) > 200 or "\n" in candidate["message"]
            or not re.fullmatch(r"[0-9a-f]{40,64}", str(candidate["source_head"]))
            or not isinstance(candidate["source_branch"], str)
            or not isinstance(candidate["files"], dict) or not candidate["files"]
            or len(candidate["files"]) > 128):
        reject("support repair candidate is invalid")
    from workflow_support_workspace import authorize as authorize_repair
    def check_authority():
        return authorize_repair(run_dir, session, hq_generation=hq_generation,
                                operation=candidate["operation_id"], files=candidate["files"])
    run, objective = check_authority()
    if run.get("fence") or run.get("status") != "accepted":
        reject("support repair requires an unfenced active coordinator")
    latest = objective["revisions"][-1]
    snapshot = read(run_dir / latest["snapshot"])
    authority = candidate["authority"]
    if (candidate["objective_sha256"] != latest["sha256"]
            or not isinstance(authority, dict) or set(authority) != {"constraint_index", "sha256"}
            or type(authority["constraint_index"]) is not int
            or not 0 <= authority["constraint_index"] < len(snapshot["constraints"])
            or hashlib.sha256(snapshot["constraints"][authority["constraint_index"]].encode()).hexdigest()
            != authority["sha256"]):
        reject("support repair lacks a current accepted authority reference")
    if hq_generation is None:
        _quiescent(run_dir)
    row = projects.get(run_dir)
    if row is None or row["state"] != "allocated" or not run.get("automatic_outer"):
        reject("support repair requires an allocated automatic source owner")
    from workflow_support_workspace import load as repair_workspace
    workspace = repair_workspace(run_dir, candidate["operation_id"])
    repo = Path(workspace["checkout"])
    allowed_root = workspace["catalog_scope"]
    if (set(candidate["files"]) != set(workspace["allocation"]["files"])
            or candidate["source_head"] != workspace["input_head"]
            or candidate["authority"] != workspace["allocation"]["authority"]):
        reject("support repair differs from its allocated source and claims")
    for path, facts in candidate["files"].items():
        relative_path(path)
        if (not path.startswith(allowed_root + "/")
                or not isinstance(facts, dict) or set(facts) != {"sha256", "mode"}
                or not isinstance(facts["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", facts["sha256"])
                or not isinstance(facts["mode"], str)
                or facts["mode"] not in {"100644", "100755"}):
            reject("support repair paths escape the source catalog or overlap product work")
    review = candidate["review"]
    if (not isinstance(review, dict) or set(review) != {"path", "sha256"}
            or not isinstance(review["path"], str) or not review["path"].startswith("context/")):
        reject("support repair review reference is invalid")
    review_bytes = read_source(run_dir, review["path"])
    if hashlib.sha256(review_bytes).hexdigest() != review["sha256"]:
        reject("support repair review changed")
    report = read(run_dir / review["path"])
    if (not isinstance(report, dict)
            or set(report) != {"schema", "outcome", "source_head", "files", "checks", "code_review", "security_review"}
            or report.get("schema") != "workflow/support-repair-review-v1"
            or report.get("outcome") != "passed" or report.get("source_head") != candidate["source_head"]
            or report.get("files") != candidate["files"]
            or not isinstance(report.get("checks"), list) or not 1 <= len(report["checks"]) <= 64
            or any(not isinstance(check, str) or not check.strip() or len(check) > 1000
                   for check in report["checks"])
            or report.get("code_review") != "passed" or report.get("security_review") != "passed"):
        reject("support repair requires complete exact-source validation and review")
    tx = _transaction_owner()
    identity = tx._identity(repo)
    if (identity["common_dir"] != workspace["common"] or identity["branch"] != workspace["branch"]
            or identity["branch"] != candidate["source_branch"]
            or tx._managed_worktree_name(tx._primary_worktree(repo), repo) is not None):
        reject("support repair source identity changed")
    operation = run_dir / "support-repairs" / candidate["operation_id"]
    with lock(run_dir.parent), tx._repository_lock(Path(identity["common_dir"])):
        locked_run, locked_objective = check_authority()
        if (locked_run.get("fence") or locked_run.get("status") != "accepted"
                or locked_objective["revisions"][-1]["sha256"] != candidate["objective_sha256"]
                or hashlib.sha256(read_source(run_dir, review["path"])).hexdigest() != review["sha256"]):
            reject("support repair authority or evidence changed before sealing")
        if hq_generation is None:
            _quiescent(run_dir)
        tx._safety_checks(repo, allow_default_branch=False)
        if tx._active_worktree_claims(tx._primary_worktree(repo), identity["ref"]):
            reject("another Worktree transaction owns the source branch")
        root_claim = tx.expected_claim_path(repo)
        if root_claim.exists():
            existing = tx._load_json(root_claim, "source transaction claim")
            tx._validate_claim(existing, repo, root_claim, historical=True)
            if existing["state"] != "COMMITTED":
                reject("a root commit transaction still owns the source")
        intent_path, result_path = operation / "intent.json", operation / "result.json"
        current = tx._identity(repo)
        if current["ref"] != identity["ref"]:
            reject("support repair source branch changed")
        intent = read(intent_path) if intent_path.exists() else None
        if intent is not None and (intent.get("candidate_sha256") != digest(candidate)
                                   or intent.get("candidate") != candidate):
            reject("support repair intent changed; preserve its original operation")
        if current["head"] == candidate["source_head"]:
            if _changed(tx, repo, candidate["source_head"]) != set(candidate["files"]):
                reject("support repair contains unrelated or missing changes")
            for path, facts in candidate["files"].items():
                mode = "100755" if (repo / path).stat().st_mode & 0o111 else "100644"
                if (hashlib.sha256(read_source(repo, path)).hexdigest() != facts["sha256"]
                        or mode != facts["mode"]):
                    reject("support repair source bytes changed")
            tree, _index = tx._preview_tree(repo, operation)
            if intent is None:
                intent = {"schema": "workflow/support-repair-intent-v1",
                          "candidate_sha256": digest(candidate), "candidate": candidate,
                          "tree": tree, "issuer_session_sha256": objectives.session_hash(session)}
                write(intent_path, intent, exclusive=True)
            elif tree != intent["tree"]:
                reject("support repair candidate tree changed")
            tx._run_git(repo, ("add", "-A"))
            if tx._index_tree(repo) != intent["tree"] or tx._has_unstaged_or_untracked(repo):
                reject("support repair staged tree differs from reviewed source")
            for path, facts in candidate["files"].items():
                blob = tx._run_git(repo, ("show", ":" + path)).stdout
                mode = tx._git_text(repo, "ls-files", "--stage", "--", path).partition(" ")[0]
                if hashlib.sha256(blob).hexdigest() != facts["sha256"] or mode != facts["mode"]:
                    reject("support repair staged content differs from its review")
            tx._run_git(repo, ("diff", "--cached", "--check"))
            tx._run_git(repo, ("commit", "-m", candidate["message"]))
            current = tx._identity(repo)
        if (intent is None or not tx._exact_direct_child(repo, candidate["source_head"], current["head"])
                or tx._git_text(repo, "rev-parse", "HEAD^{tree}") != intent["tree"]
                or tx._git_text(repo, "show", "-s", "--format=%B", "HEAD") != candidate["message"]
                or tx._status(repo)):
            reject("support repair is not the journaled clean direct child")
        committed = set(filter(None, tx._run_git(repo, ("diff", "--name-only", "--no-renames", "-z",
                                                        candidate["source_head"], "HEAD")).stdout.decode().split("\0")))
        if committed != set(candidate["files"]):
            reject("support repair commit changed unreviewed paths")
        for path, facts in candidate["files"].items():
            blob = tx._run_git(repo, ("show", "HEAD:" + path)).stdout
            mode = tx._git_text(repo, "ls-tree", "HEAD", "--", path).partition(" ")[0]
            if hashlib.sha256(blob).hexdigest() != facts["sha256"] or mode != facts["mode"]:
                reject("support repair committed content differs from its review")
        result = {"schema": "workflow/support-repair-result-v1", "status": "committed",
                  "candidate_sha256": digest(candidate), "head": current["head"], "tree": intent["tree"]}
        if result_path.exists():
            if read(result_path) != result:
                reject("support repair result changed")
        else:
            write(result_path, result, exclusive=True)
        from workflow_support_workspace import reviewed
        reviewed(run_dir, candidate["operation_id"], result)
        return result
