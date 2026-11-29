"""SDLC-owned admission and recovery using the shared protected merge broker."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import quote

from workflow_state import WorkflowError, digest, lock, read, write
from workflow_objectives import _git, authorize_coordinator, check_dispatch
from workflow_program import accepted
from workflow_qualification import target, require
from workflow_delivery_admission import verify_receipt

CONTRACT = "workflow/sdlc-delivery-v2"


def broker():
    from workflow_intake import _load_skill_support
    modules = _load_skill_support("protected-merge", __file__, "worktree/scripts/workflow_delivery.py", source_only=True)
    return modules["merge_gate"], modules["merge_completion"]


def _authorize(run_dir, *, effects=False):
    from agent_runtime import native_session_id
    authorize_coordinator(run_dir, native_session_id(), owner="agentic-sdlc")
    if effects:
        check_dispatch(run_dir)


def _root(run_dir, execution_id):
    require(isinstance(execution_id, str) and re.fullmatch(r"SLICE-[0-9]{3,}", execution_id), "delivery requires a slice identity")
    return run_dir / "delivery" / execution_id


def _remote(api, completion):
    default = api.repo_info()["default_branch"]
    if completion["boundary"] == "merge-verified":
        require(api.repo == completion["repository"] and default == completion["base"], "repository/default changed outside accepted authority")
    value = api.api("contents/.github/merge-policy.json?ref=" + quote(default, safe=""))
    policy = json.loads(base64.b64decode(value["content"], validate=False))
    require(policy.get("schema") == "merge-policy/v1" and policy.get("sdlc_contract") == CONTRACT,
            "compatible protected SDLC workflows must already be installed")
    require(not any(r["type"] == "merge_queue" for r in api.pages("rules/branches/" + quote(default, safe=""))),
            "merge queues are not supported by SDLC delivery")
    effects = {policy["merge_workflow"], policy["completion_workflow"]} | {w["file"] for w in policy["ci_workflows"]}
    if policy.get("pages_enabled"):
        effects.add("pages")
    if completion["boundary"] == "merge-verified":
        require(effects <= set(completion["merge_effects"]), "merge-triggered effects exceed accepted authority")
    return policy


def _operators(api):
    value = json.loads(api.api("actions/variables/MERGE_OPERATOR_IDS")["value"])
    require(isinstance(value, list) and value and all(type(v) is int and v > 0 for v in value),
            "protected operator allowlist is missing or invalid")
    return value


def _scope(expected, execution_id, repository, *, merge=False):
    policy = expected["completion"]
    require(policy["boundary"] in {"reviewed-pr", "merge-verified"},
            "local completion does not authorize remote delivery")
    if merge:
        require(policy["boundary"] == "merge-verified" and execution_id in policy["delivery_scope"],
                "run is not opted in to merging this delivery slice")
    remote = _git(expected["project"], "remote", "get-url", "origin")
    require(remote in {f"https://github.com/{repository}.git", f"https://github.com/{repository}", f"git@github.com:{repository}.git"},
            "PR repository differs from the accepted source checkout")
    from workflow_interop import inspect_anchor
    require(inspect_anchor(expected["project"]).get("status") == "unmanaged",
            "unattended delivery requires the unmanaged source checkout")


def attest(run_dir, execution_id, review, admission):
    _authorize(run_dir, effects=True)
    root = _root(run_dir, execution_id)
    with lock(run_dir.parent), lock(root):
        _authorize(run_dir, effects=True)
        require(not (root / "submission.json").exists(), "submitted deliveries cannot be re-attested")
        expected = target(run_dir, execution_id)
        receipt = verify_receipt(run_dir, admission)
        require(receipt["execution_id"] == execution_id, "admission belongs to another slice")
        _scope(expected, execution_id, review["repository"])
        gate, _completion = broker()
        api = gate.GitHub(review["repository"])
        policy = _remote(api, expected["completion"]) if expected["completion"]["boundary"] == "merge-verified" else None
        pr = api.api(f"pulls/{review['pr']}")
        require(review["head"] == expected["head"] and review["base_sha"] == pr["base"]["sha"], "review/promotion/base drift")
        evidence = {**review, "sdlc": {"schema": CONTRACT, "execution_id": execution_id,
                    "objective_sha256": expected["objective_sha256"], "basis_sha256": expected["basis_sha256"],
                    "admission_sha256": admission["sha256"],
                    "candidate": {"head": receipt["head"], "tree": receipt["tree"]},
                    "uat": receipt["uat"], "criteria": sorted(receipt["criteria"])}}
        # The caller performed report-only review; the broker authenticates its
        # COMMENT attestation. This does not masquerade as a GitHub approval.
        _authorize(run_dir, effects=True)
        require(target(run_dir, execution_id) == expected, "review authority changed before publication")
        posted = gate.attest(api, review["pr"], evidence)
        value = {"schema": CONTRACT, "execution_id": execution_id, "status": "reviewed-pr",
                 "review_id": posted["id"], "review": evidence, "admission": admission,
                 "policy_sha256": digest(policy)}
        write(root / "review.json", value)
        return value


def submit(run_dir, execution_id):
    _authorize(run_dir, effects=True)
    root = _root(run_dir, execution_id)
    with lock(run_dir.parent), lock(root):
        _authorize(run_dir, effects=True)
        require(not (root / "submission.json").exists(), "submission already attempted; reconcile without resubmitting")
        expected = target(run_dir, execution_id)
        reviewed = read(root / "review.json")
        review = reviewed["review"]
        _scope(expected, execution_id, review["repository"], merge=True)
        receipt = verify_receipt(run_dir, reviewed["admission"])
        require(receipt["execution_id"] == execution_id and review["sdlc"]["admission_sha256"] == digest(receipt)
                and review["sdlc"]["objective_sha256"] == expected["objective_sha256"], "review admission is stale")
        gate, _completion = broker()
        api = gate.GitHub(review["repository"])
        policy = _remote(api, expected["completion"])
        require(digest(policy) == reviewed["policy_sha256"], "protected policy changed; review again")
        allowed = _operators(api)
        pr, _files, remote_review = gate.snapshot(api, review["pr"], expected["head"], policy, reviewed["review_id"], allowed_ids=allowed)
        require(pr["base"]["sha"] == review["base_sha"], "base drift requires corrective integration and fresh admission")
        # Strict review_record validation binds this exact SDLC receipt remotely.
        require(remote_review == review, "remote review differs from the admitted evidence")
        actor = gate.gh(["api", "--hostname", "github.com", "user"])["id"]
        require(actor in allowed, "current operator is not admitted by the protected broker")
        value = {"schema": CONTRACT, "execution_id": execution_id, "status": "submission-attempted",
                 "repository": api.repo, "pr": review["pr"], "head": expected["head"],
                 "base": review["base"], "base_sha": review["base_sha"], "review_id": reviewed["review_id"],
                 "method": expected["completion"]["method"], "actor": actor,
                 "objective_sha256": expected["objective_sha256"], "review_sha256": digest(reviewed),
                 "policy": policy, "attempted_at": datetime.now(timezone.utc).isoformat(),
                 **gate.source_identity(pr)}
        _authorize(run_dir, effects=True)
        require(target(run_dir, execution_id) == expected, "merge authority changed before dispatch")
        write(root / "submission.json", value, exclusive=True)
        response = api.api(f"actions/workflows/{policy['merge_workflow']}/dispatches", "POST",
                           {"ref": value["base"], "inputs": {k: str(value[k]) for k in ("pr", "head", "review_id", "method")}})
        require(type(response.get("workflow_run_id")) is int and response["workflow_run_id"] > 0,
                "dispatch outcome is ambiguous; reconcile without resubmitting")
        value.update(status="submitted", run_id=response["workflow_run_id"], run_attempt=1)
        write(root / "submission.json", value)
        return value


def _match_intent(intent, submission):
    require(all(intent.get(k) == submission.get(k) for k in
                ("repository", "pr", "head", "base", "base_sha", "review_id", "method",
                 "base_repository_id", "head_repository_id", "head_repository", "head_ref")),
            "broker intent does not match the exact submitted delivery")


def reconcile(run_dir, execution_id):
    _authorize(run_dir)
    root = _root(run_dir, execution_id)
    with lock(root):
        value = read(root / "submission.json")
        gate, completion = broker()
        api = gate.GitHub(value["repository"])
        policy = value["policy"]
        allowed = _operators(api)
        if not value.get("run_id"):
            matches = []
            runs = api.pages(f"actions/workflows/{policy['merge_workflow']}/runs?event=workflow_dispatch", "workflow_runs")
            for run in runs:
                if (run["created_at"] < value["attempted_at"][:19] + "Z" or run["actor"]["id"] != value["actor"]
                        or run["head_branch"] != value["base"]):
                    continue
                try:
                    intent = completion.read_intent(api, run["id"], run["run_attempt"], value["pr"], value["head"], policy, allowed_ids=allowed)
                    _match_intent(intent, value)
                except (gate.Blocked, gate.Pending, WorkflowError):
                    continue
                matches.append((run["id"], run["run_attempt"]))
            require(len(matches) == 1, "ambiguous submission remains unverified; do not repeat dispatch")
            value.update(run_id=matches[0][0], run_attempt=matches[0][1], status="submitted")
            write(root / "submission.json", value)
        intent = completion.read_intent(api, value["run_id"], value["run_attempt"], value["pr"], value["head"], policy, allowed_ids=allowed)
        _match_intent(intent, value)
        reviewed = read(root / "review.json")
        require(digest(reviewed) == value["review_sha256"] and intent.get("sdlc") == reviewed["review"]["sdlc"],
                "protected intent differs from the admitted admission")
        try:
            result = completion.merged_result(api, intent)
        except gate.Pending:
            return {"status": "submitted", "execution_id": execution_id}
        value.update(status="merged", result_sha=result)
        write(root / "submission.json", value)
        try:
            ci = completion.verify_or_dispatch(api, intent, policy, dispatch=False)
            require(ci["outcome"] == "ci-verified", "merged result checks are pending")
            pages = completion.verify_pages(api, intent) if policy.get("pages_enabled") else {"outcome": "not-applicable"}
            require(pages["outcome"] in {"pages-verified", "not-applicable"}, "merged result publication is pending")
        except (gate.Blocked, gate.Pending, WorkflowError):
            value.update(status="merged-verification-failed")
            write(root / "submission.json", value)
            raise WorkflowError("MERGED_VERIFICATION_FAILED", "merged, verification failed or pending; dependent delivery is paused") from None
        reviewed = read(root / "review.json")
        require(digest(reviewed) == value["review_sha256"], "review receipt changed after submission")
        record = {"schema": "workflow/delivery-completion-v1", "execution_id": execution_id,
                  "status": "result-verified", "submission_sha256": digest(value), "intent": intent,
                  "review": reviewed, "ci": ci, "pages": pages, "result_sha": result}
        write(root / "completion.json", record)
        return record


LOCAL_COMPLETION = "workflow/local-delivery-completion-v1"


def completion_admission(value):
    """Read the admission from an owner-verified completion of either boundary."""
    return value["admission"] if value["schema"] == LOCAL_COMPLETION else value["review"]["admission"]


def completion_candidate(value):
    return value["result_sha"] if value["schema"] == LOCAL_COMPLETION else value["intent"]["head"]


def complete_local(run_dir, execution_id, admission):
    """Complete one admitted local slice without releasing the outer run lease."""
    _authorize(run_dir, effects=True)
    root = _root(run_dir, execution_id)
    with lock(run_dir.parent), lock(root):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "delivery", execution_id)
        _authorize(run_dir, effects=True)
        if (root / "completion.json").exists():
            value = verify_completion(run_dir, read(root / "completion.json"))
            require(value["schema"] == LOCAL_COMPLETION and value["admission"] == admission,
                    "completed slice is immutable")
            coordinator = read(run_dir / "execution" / execution_id / "coordinator.json")
            if coordinator.get("factory_epoch") is not None:
                from workflow_composition import complete
                complete(run_dir, execution_id)
            return value
        from workflow_composition import execution_quiescent
        execution_quiescent(run_dir, execution_id)
        expected = target(run_dir, execution_id)
        require(expected["completion"]["boundary"] == "local-promoted",
                "accepted objective does not authorize local slice completion")
        require(accepted(run_dir)[0].get("automatic_outer"),
                "local document programs require an automatic managed outer")
        require(not any((root / name).exists() for name in ("review.json", "submission.json")),
                "remote delivery already started for this slice")
        receipt = verify_receipt(run_dir, admission)
        require(receipt["execution_id"] == execution_id and receipt["head"] == expected["head"],
                "local admission belongs to another candidate")
        coordinator = read(run_dir / "execution" / execution_id / "coordinator.json")
        require(coordinator.get("status") == "done" and coordinator.get("final_evidence")
                and coordinator.get("promoted_head") == receipt["head"],
                "local completion requires finished promotion, cleanup and final gates")
        pointer = read(run_dir / "objective-impact/execution" / (execution_id + ".json"))
        value = {"schema": LOCAL_COMPLETION, "status": "local-promoted",
                 "execution_id": execution_id, "objective_sha256": receipt["objective_sha256"],
                 "admission": admission, "basis": pointer,
                 "coordinator_sha256": digest(coordinator),
                 "result_sha": receipt["head"], "result_tree": receipt["tree"]}
        # The producer index makes interrupted publication recoverable without
        # letting an arbitrary caller-authored completion stand as owner proof.
        index = root / "local-produced.json"
        produced = {"schema": "workflow/local-delivery-producer-v1", "sha256": digest(value)}
        if index.exists():
            require(read(index) == produced, "local completion publication changed during recovery")
        else:
            write(index, produced, exclusive=True)
        write(root / "completion.json", value, exclusive=True)
        verified = verify_completion(run_dir, value)
        if coordinator.get("factory_epoch") is not None:
            from workflow_composition import complete
            complete(run_dir, execution_id)
        return verified


def _verify_local(run_dir, value):
    from workflow_objectives import validate_run
    from workflow_impact import canonical_digest
    from workflow_inputs import verify_basis
    from workflow_task_acceptance import repository
    execution = value["execution_id"]
    root = _root(run_dir, execution)
    require(value.get("status") == "local-promoted"
            and read(root / "local-produced.json") == {
                "schema": "workflow/local-delivery-producer-v1", "sha256": digest(value)},
            "local completion is not an immutable owner-produced receipt")
    _run, objective = validate_run(run_dir, owner="agentic-sdlc")
    revision = next((r for r in objective["revisions"] if r["sha256"] == value["objective_sha256"]), None)
    require(revision is not None, "local completion is outside accepted revision ancestry")
    snapshot = read(run_dir / revision["snapshot"])
    require(snapshot["completion"]["boundary"] == "local-promoted",
            "local completion lacks accepted local authority")
    pointer = value["basis"]
    fingerprint = pointer.get("sha256", "")
    require(pointer.get("schema") == "workflow/execution-basis-pointer-v2"
            and re.fullmatch(r"[0-9a-f]{64}", fingerprint)
            and pointer.get("path") == f"bases/{execution}/{fingerprint}.json",
            "local completion basis pointer changed")
    basis = read(run_dir / pointer["path"])
    require(canonical_digest(basis) == fingerprint and basis["execution_id"] == execution
            and basis["objective_sha256"] == value["objective_sha256"],
            "local completion frozen basis changed")
    verify_basis(run_dir, basis)
    coordinator = read(run_dir / "execution" / execution / "coordinator.json")
    require(digest(coordinator) == value["coordinator_sha256"] and coordinator["status"] == "done"
            and coordinator["promoted_head"] == value["result_sha"],
            "completed local execution changed")
    receipt = verify_receipt(run_dir, value["admission"], current=False)
    require(receipt["execution_id"] == execution and receipt["head"] == value["result_sha"]
            and receipt["tree"] == value["result_tree"]
            and receipt["basis_sha256"] == digest(basis)
            and receipt["objective_sha256"] == value["objective_sha256"]
            and receipt["inputs"] == snapshot["inputs"], "local completion admission changed")
    require(_git(repository(run_dir), "rev-parse", value["result_sha"] + "^{tree}") == value["result_tree"],
            "local completion Git result changed")
    return value, receipt


def verify_completion(run_dir, value):
    completed, _receipt = verify_completion_with_admission(run_dir, value)
    return completed


def verify_completion_with_admission(run_dir, value):
    """Verify current evidence once and return the completion and its admission."""
    if value.get("schema") == LOCAL_COMPLETION:
        return _verify_local(run_dir, value)
    root = _root(run_dir, value["execution_id"])
    require(value.get("schema") == "workflow/delivery-completion-v1" and value.get("status") == "result-verified",
            "slice completion lacks verified merge results")
    submission = read(root / "submission.json")
    require(digest(submission) == value["submission_sha256"] and submission["status"] == "merged"
            and value["result_sha"] == submission["result_sha"] == value["ci"]["result_sha"]
            and value["ci"]["outcome"] == "ci-verified"
            and value["pages"]["outcome"] in {"pages-verified", "not-applicable"}, "merged-result evidence changed")
    _match_intent(value["intent"], submission)
    require(digest(value["review"]) == submission["review_sha256"], "review evidence changed")
    receipt = verify_receipt(run_dir, value["review"]["admission"], current=False)
    return value, receipt


def phase_exit(run_dir, phase_id, admissions):
    _authorize(run_dir)
    run, _latest, snapshot = accepted(run_dir)
    from workflow_program import verify_inputs
    program = verify_inputs(run_dir, Path(run["project_root"]))["definition"]
    phase = next((p for p in program["phases"] if p["id"] == phase_id), None)
    require(phase is not None, "unknown phase exit")
    slices = [s["id"] for s in program["slices"] if s["phase"] == phase_id]
    for slice_id in slices:
        verify_completion(run_dir, read(_root(run_dir, slice_id) / "completion.json"))
    value = {"schema": "workflow/phase-exit-v2", "phase": phase_id, "definition_sha256": digest(phase),
             "inputs": snapshot["inputs"], "admissions": admissions, "slices": slices}
    verify_phase_exit(run_dir, value, phase)
    write(run_dir / "program" / "phase-exits" / (phase_id + ".json"), value)
    return value


def verify_phase_exit(run_dir, value, phase):
    inputs = accepted(run_dir)[2]["inputs"]
    program = read(run_dir / "program" / (inputs["program_sha256"] + ".json"))
    require(digest(program) == inputs["program_sha256"], "phase program changed")
    phases = {p["id"]: p for p in program["phases"]}
    pending, verified = [(value, phase)], set()
    while pending:
        record, definition = pending.pop()
        require(phases.get(definition["id"]) == definition, "phase definition differs from its accepted program")
        if definition["id"] in verified:
            continue
        _verify_phase_record(run_dir, record, definition, program)
        verified.add(definition["id"])
        for parent in definition["depends_on"]:
            pending.append((read(run_dir / "program/phase-exits" / (parent + ".json")), phases[parent]))


def _verify_phase_record(run_dir, value, phase, program):
    require(value.get("schema") == "workflow/phase-exit-v2" and value.get("phase") == phase["id"]
            and value.get("definition_sha256") == digest(phase),
            "phase exit basis is stale")
    require(value["slices"] == [s["id"] for s in program["slices"] if s["phase"] == phase["id"]],
            "phase completion omits frozen slice membership")
    require(isinstance(value["admissions"], list) and value["admissions"], "phase has no executed exit evidence")
    from workflow_program import verify_inputs, completion_project
    current_basis = verify_inputs(run_dir, completion_project(run_dir))["bundle"]["obligation_basis"]
    covered = set()
    for reference in value["admissions"]:
        receipt = verify_receipt(run_dir, reference, current=False)
        require(receipt["execution_id"] in value["slices"] + ["PHASE:" + phase["id"]], "phase evidence belongs elsewhere")
        covered.update(c for c in receipt["criteria"] if receipt["obligation_basis"].get(c) == current_basis.get(c))
    required = set(phase["exit_criteria"]) - set(program["uat_criteria"])
    require(set(required) <= covered, "phase implementation exit obligations are incomplete")
    for slice_id in value["slices"]:
        verify_completion(run_dir, read(_root(run_dir, slice_id) / "completion.json"))


def prepare_source(run_dir, project, execution_id):
    """After verified delivery only, start the next candidate from current default."""
    from workflow_program import verify_inputs
    program = verify_inputs(run_dir, project)
    if not program:
        return
    run, _latest, snapshot = accepted(run_dir)
    slices = program["definition"]["slices"]
    index = next(i for i, row in enumerate(slices) if row["id"] == execution_id)
    if index == 0:
        require(_git(project, "branch", "--show-current") == run["source_branch"], "initial selected source branch changed")
        _git(project, "merge-base", "--is-ancestor", run["source_head"], "HEAD")
        return
    prior = read(_root(run_dir, slices[index - 1]["id"]) / "completion.json")
    verify_completion(run_dir, prior)
    require(not _git(project, "status", "--porcelain"), "next delivery source must be clean")
    default = prior["intent"]["base"]
    branch = f"codex/sdlc-{run_dir.name}-{execution_id.lower()}"
    pointer = run_dir / "delivery" / execution_id / "source.json"
    if pointer.exists():
        identity = read(pointer)
        require(_git(project, "branch", "--show-current") == branch
                and _git(project, "rev-parse", "HEAD") == identity["head"]
                and identity["prior_completion_sha256"] == digest(prior), "next source branch changed")
        return
    _scope({"project": project, "completion": snapshot["completion"]}, execution_id,
           snapshot["completion"].get("repository", ""), merge=True)
    coordinator = read(run_dir / "execution" / slices[index - 1]["id"] / "coordinator.json")
    original = {"branch": coordinator["base_branch"], "head": coordinator["promoted_head"]}
    intent_path = pointer.with_name("source-intent.json")
    if intent_path.exists():
        intent = read(intent_path)
        require(intent["prior_completion_sha256"] == digest(prior) and intent["source"] == original
                and intent["branch"] == branch and intent["default"] == default, "next-source transaction changed")
    else:
        require(_git(project, "branch", "--show-current") == original["branch"]
                and _git(project, "rev-parse", "HEAD") == original["head"], "SOURCE_DRIFT: prior delivered checkout changed")
        from git_promotion import resolve_remote_default
        remote = resolve_remote_default(project)
        require(remote["default_branch"] == default == snapshot["completion"]["base"], "remote default changed outside accepted scope")
        _git(project, "merge-base", "--is-ancestor", prior["result_sha"], remote["default_head"])
        intent = {"source": original, "branch": branch, "head": remote["default_head"], "default": default,
                  "prior_completion_sha256": digest(prior)}
        write(intent_path, intent, exclusive=True)
    current = {"branch": _git(project, "branch", "--show-current"), "head": _git(project, "rev-parse", "HEAD")}
    require(current in (original, {"branch": branch, "head": intent["head"]}), "source drift during next-branch recovery")
    if current["branch"] != branch:
        require(not _git(project, "branch", "--list", branch), "unexpected existing delivery branch")
        _git(project, "switch", "-c", branch, intent["head"])
    write(pointer, intent, exclusive=True)
