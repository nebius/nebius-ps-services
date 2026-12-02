"""Publish reviewed material inputs at a quiescent factory aggregate.

This is only the source/pair/commit step of ordinary material steering. It does
not accept an objective, advance an epoch, rebind candidates or carry old PASS.
The queued change remains fenced until those existing owners finish.
"""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import tempfile

import workflow_execution as engine
import workflow_factory as factory
from workflow_state import digest, lock, read


def require(condition, message):
    if not condition:
        raise engine.ExecutionError("FACTORY_MATERIAL_INVALID", message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _reference(run, reference):
    from project_specs_lib.source_bundle import read_source, relative_path
    require(isinstance(reference, dict) and set(reference) == {"path", "sha256"},
            "material input requires an exact private artifact reference")
    relative_path(reference["path"])
    require(reference["path"].startswith("context/"), "material input must remain in coordinator context")
    raw = read_source(run, reference["path"])
    require(_sha(raw) == reference["sha256"], "material input artifact changed")
    return raw


def _file(project, name):
    from workflow_material_adoption_git import _read_regular, FILE_LIMIT
    path = project / name
    if not path.exists() and not path.is_symlink():
        return None
    raw, mode = _read_regular(path, root=project, limit=FILE_LIMIT)
    return {"sha256": _sha(raw), "bytes": len(raw), "mode": mode}


def _candidate(run, project, proposal, accepted):
    """Validate a complete prospective bundle before any canonical write."""
    from workflow_objectives import normalize
    from project_specs_lib.source_bundle import read_source, relative_path, validate_bundle
    required = {"schema", "objective_before", "objective_after", "aggregate_head", "files", "review", "message"}
    require(isinstance(proposal, dict) and set(proposal) == required
            and proposal["schema"] == "workflow/factory-material-proposal-v1", "invalid material proposal")
    objective = normalize(proposal["objective_after"])
    require(objective == proposal["objective_after"] and objective.get("inputs") and accepted.get("inputs"),
            "material publication requires normalized source objectives")
    require({k: v for k, v in objective.items() if k not in {"inputs", "provenance", "clarifications"}}
            == {k: v for k, v in accepted.items() if k not in {"inputs", "provenance", "clarifications"}}
            and objective["inputs"]["program_sha256"] == accepted["inputs"]["program_sha256"],
            "material publication must preserve objective scope, policy and program")
    require(isinstance(proposal["message"], str) and 1 <= len(proposal["message"]) <= 200
            and "\n" not in proposal["message"] and "\r" not in proposal["message"], "invalid material commit subject")
    files = proposal["files"]
    require(isinstance(files, dict) and 3 <= len(files) <= 128, "material file inventory is invalid")
    raw_files = {}
    for name, row in files.items():
        relative_path(name)
        require(isinstance(row, dict) and set(row) == {"before", "after"}
                and isinstance(row["after"], dict) and set(row["after"]) == {"artifact", "mode"}
                and row["after"]["mode"] == 0o644, "material files must be regular source data")
        before = row["before"]
        require(before is None or (isinstance(before, dict) and set(before) == {"sha256", "bytes", "mode"}
                and before["mode"] == 0o644 and type(before["bytes"]) is int and before["bytes"] >= 0),
                "material preimage is invalid")
        raw_files[name] = _reference(run, row["after"]["artifact"])
    old_path, new_path = accepted["inputs"]["manifest"], objective["inputs"]["manifest"]
    require(new_path != old_path and new_path in files and files[new_path]["before"] is None
            and old_path not in files and {"docs/requirements.md", "docs/design.md"} <= files.keys(),
            "publish a distinct manifest and a complete pair; retain the accepted manifest")
    old_raw = read_source(project, old_path)
    require(_sha(old_raw) == accepted["inputs"]["manifest_sha256"], "accepted source manifest changed")
    old, new = json.loads(old_raw), json.loads(raw_files[new_path])
    require(_sha(raw_files[new_path]) == objective["inputs"]["manifest_sha256"], "prospective manifest digest differs")
    require({k: v for k, v in old.items() if k not in {"sources", "planning"}}
            == {k: v for k, v in new.items() if k not in {"sources", "planning"}}
            and [{k: v for k, v in row.items() if k != "sha256"} for row in old["sources"]]
            == [{k: v for k, v in row.items() if k != "sha256"} for row in new["sources"]],
            "material source correction must preserve identifiers, coverage and source ownership")
    names = {row["path"] for row in new["sources"]}
    allowed = names | {new_path, "docs/requirements.md", "docs/design.md", "docs/implementation-plan.md",
                       "README.md", "CHANGELOG.md"}
    require(set(files) <= allowed, "material publication contains a non-source file")
    review = json.loads(_reference(run, proposal["review"]))
    bound = {k: v for k, v in proposal.items() if k != "review"}
    require(review == {"schema": "workflow/factory-material-review-v1", "proposal_sha256": digest(bound),
                       "disposition": "approved", "historical_evidence": "retain",
                       "current_evidence": "fresh-qualification-required"}, "material review does not bind this correction")
    with tempfile.TemporaryDirectory(prefix="workflow-material-preview-") as directory:
        preview = Path(directory).resolve()
        for name in names | {new_path, "docs/requirements.md", "docs/design.md"}:
            raw = raw_files[name] if name in raw_files else read_source(project, name)
            path = preview / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        bundle = validate_bundle(preview, new_path, objective["inputs"]["manifest_sha256"])
    return raw_files, bundle


def _git_commit(run, project, repo, intent, directory, proposal):
    from workflow_revision import _git, _raw_git, _changed_paths
    from workflow_source_revision import _index_flags, _reviewed_git_files
    from workflow_interop import load, validate_contract_lease, record_promotion
    parent = proposal["aggregate_head"]
    scope = project.relative_to(repo)
    allowed = {(scope / name).as_posix() for name in proposal["files"]}
    require(engine.branch(repo) == intent["branch"], "material aggregate branch changed")
    _index_flags(repo)
    reviewed = {name: {"after": {"sha256": row["after"]["artifact"]["sha256"], "mode": "100644"}}
                for name, row in proposal["files"].items()}
    path = directory / "commit.json"
    if engine.head(repo) == parent:
        if load(run) is not None:
            validate_contract_lease(run, project, parent)
        require(_changed_paths(repo, parent) <= allowed, "material aggregate contains unrelated changes")
        _git(repo, "add", "-A")
        staged = set(filter(None, _raw_git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z").decode().split("\0")))
        require(staged and staged <= allowed, "material staging contains unrelated changes")
        _reviewed_git_files(repo, scope, reviewed)
        commit = {"intent_sha256": digest(intent), "parent": parent, "tree": _git(repo, "write-tree"),
                  "message": proposal["message"]}
        factory.immutable(path, commit)
        _git(repo, "commit", "-m", proposal["message"])
    commit = read(path)
    current = engine.head(repo)
    require(commit["intent_sha256"] == digest(intent) and commit["parent"] == parent
            and commit["message"] == proposal["message"] and engine.clean(repo)
            and _git(repo, "rev-list", "--parents", "-n", "1", current).split() == [current, parent]
            and _git(repo, "rev-parse", current + "^{tree}") == commit["tree"]
            and _git(repo, "show", "-s", "--format=%s", current) == commit["message"],
            "material source commit differs from its immutable intent")
    _reviewed_git_files(repo, scope, reviewed, tree=current)
    record_promotion(run, project, current)
    return current


def publish(run, proposal, *, expected_epoch, session):
    """Authenticated, exact-replay source publication without execution fiction."""
    from workflow_objectives import authorize_coordinator
    from workflow_author_operations import guard_mutation, _publish_data
    from project_specs_lib.transaction import publish_spec_pair
    with lock(run.parent):
        state, binding = authorize_coordinator(run, session, owner="agentic-sdlc")
        guard_mutation(run, "pair")
        request = factory.publication_ready(run)
        require(request["before"] == expected_epoch and digest(factory.epoch(run)) == expected_epoch
                and request["proposal"]["sha256"] == digest(proposal)
                and read(run / request["proposal"]["reference"]) == proposal,
                "queue the exact material proposal at its original epoch")
        latest = binding["revisions"][-1]
        require(proposal.get("objective_before") == latest["sha256"], "material objective predecessor changed")
        project, repo = Path(state["project_root"]), Path(state["git_root"])
        raw_files, bundle = _candidate(run, project, proposal, read(run / latest["snapshot"]))
        if engine.head(repo) == proposal["aggregate_head"]:
            from workflow_source_revision import _index_flags
            from workflow_interop import load, validate_contract_lease
            _index_flags(repo)
            if load(run) is not None:
                validate_contract_lease(run, project, proposal["aggregate_head"])
        identity = digest(proposal)
        directory = run / "factory/material" / identity
        intent_path = directory / "intent.json"
        intent = {"schema": "workflow/factory-material-intent-v1", "proposal_sha256": identity,
                  "epoch": expected_epoch, "objective": latest["sha256"], "request_sha256": digest(request),
                  "project": str(project), "repo": str(repo), "branch": engine.branch(repo),
                  "bundle_sha256": digest(bundle)}
        if not intent_path.exists():
            require(engine.head(repo) == proposal["aggregate_head"] and engine.clean(repo),
                    "material publication requires the exact clean aggregate predecessor")
            require(all(_file(project, name) == row["before"] for name, row in proposal["files"].items()),
                    "material source preimage changed")
            factory.immutable(intent_path, intent)
        require(read(intent_path) == intent, "material publication replay changed")
        # A completed commit is independently verified and its promotion retried;
        # the pair transaction need not be rerun against a later Git HEAD.
        if engine.head(repo) == proposal["aggregate_head"]:
            for name, row in proposal["files"].items():
                after = {"sha256": _sha(raw_files[name]), "bytes": len(raw_files[name]), "mode": 0o644}
                require(_file(project, name) in (row["before"], after), "material source changed during publication")
                if name in {"docs/requirements.md", "docs/design.md"} or _file(project, name) == after:
                    continue
                require((project / name).parent.is_dir(), "material destination parent must already exist")
                _publish_data(project, name, row["before"], {"base64": base64.b64encode(raw_files[name]).decode(),
                              "sha256": after["sha256"], "mode": after["mode"]})
            publish_spec_pair(project, requirements_candidate=raw_files["docs/requirements.md"],
                design_candidate=raw_files["docs/design.md"], expected_git_head=proposal["aggregate_head"],
                expected_requirements_sha256=proposal["files"]["docs/requirements.md"]["before"]["sha256"],
                expected_design_sha256=proposal["files"]["docs/design.md"]["before"]["sha256"],
                operation_id="factory-material-" + identity, expected_objective_sha256=latest["sha256"],
                expected_basis_sha256=None)
        head = _git_commit(run, project, repo, intent, directory, proposal)
        result = {"schema": "workflow/factory-material-result-v1", "status": "PUBLISHED_REPLAN_REQUIRED",
                  "proposal_sha256": identity, "intent_sha256": digest(intent), "head": head,
                  "objective_after_sha256": digest(proposal["objective_after"]), "epoch_before": expected_epoch}
        factory.immutable(directory / "result.json", result)
        return result
