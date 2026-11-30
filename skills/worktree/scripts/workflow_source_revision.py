"""Typed source-input correction; original evidence remains immutable."""

import copy
import hashlib
import json
import re
import stat
from pathlib import Path

import workflow_execution as engine
from workflow_state import digest, read, stable

DECLARATION = "workflow/source-revision-declaration-v1"
ELIGIBILITY = "workflow/source-revision-eligibility-v1"
REVIEW = "workflow/source-revision-review-v1"
BUNDLE_PROJECTION = "workflow/validated-source-bundle-projection-v1"
HASH = re.compile(r"[0-9a-f]{64}\Z")


def quiescent_source_context(run, execution, session, *, helper_review=None, admitted=None):
    """Read post-seal diagnostic proof without adopting an execution basis."""
    from project_specs_lib.contracts import ProjectSpecError
    from workflow_quiescent_source import context
    try:
        return context(run, execution, session, helper_review=helper_review, admitted=admitted)
    except ProjectSpecError as error:
        raise engine.ExecutionError(error.code, str(error)) from error


def verify_quiescent_source_context(run, execution, proof):
    """Replay immutable post-seal evidence; never grants current authority."""
    from project_specs_lib.contracts import ProjectSpecError
    from workflow_quiescent_source import verify
    try:
        return verify(run, execution, proof)
    except ProjectSpecError as error:
        raise engine.ExecutionError(error.code, str(error)) from error


def require(condition, message):
    if not condition:
        raise engine.ExecutionError("SOURCE_REVISION_INVALID", message)


def private_record(run, path, directory):
    path = Path(path).absolute()
    require(path.is_relative_to(run / directory) and ".." not in path.parts,
            "source revision evidence escaped its owner")
    value = read(path)
    require(isinstance(value, dict) and len(stable(value)) <= 4 * 1024 * 1024,
            "source revision evidence is not a bounded object")
    engine._reject_sensitive_evidence(json.dumps(value, sort_keys=True))
    return value


def file_record(project, name):
    from project_specs_lib.source_bundle import read_source
    before = (project / name).lstat()
    content = read_source(project, name)
    metadata = (project / name).lstat()
    fields = ("st_dev", "st_ino", "st_mode", "st_uid", "st_nlink", "st_size", "st_mtime_ns", "st_ctime_ns")
    require(tuple(getattr(before, key) for key in fields) == tuple(getattr(metadata, key) for key in fields)
            and stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1,
            "source revision file must be regular and unlinked")
    return {"sha256": hashlib.sha256(content).hexdigest(),
            "mode": "100755" if metadata.st_mode & 0o111 else "100644"}


def _index_flags(integration):
    from workflow_revision import _raw_git
    flags = _raw_git(integration, "ls-files", "-v", "-z").split(b"\0")
    require(not any(row and (row[:1].islower() or row[:1] == b"S") for row in flags),
            "source revision cannot hide changes with index flags")


def _reviewed_git_files(integration, scope, files, *, tree=None):
    """Bind reviewed modes as well as blobs, independently of core.filemode."""
    from workflow_revision import _raw_git
    for name, row in files.items():
        path = (Path(scope) / name).as_posix()
        if tree is None:
            entry = _raw_git(integration, "ls-files", "--stage", "-z", "--", path).decode()
            pattern = row["after"]["mode"] + r" [0-9a-f]{40,64} 0\t" + re.escape(path) + "\0"
            blob = ":" + path
        else:
            entry = _raw_git(integration, "ls-tree", "-z", tree, "--", path).decode()
            pattern = row["after"]["mode"] + r" blob [0-9a-f]{40,64}\t" + re.escape(path) + "\0"
            blob = tree + ":" + path
        require(re.fullmatch(pattern, entry), "reviewed source Git mode or stage changed")
        require(hashlib.sha256(_raw_git(integration, "show", blob)).hexdigest() == row["after"]["sha256"],
                "reviewed source Git bytes changed")


def _bundle_projection(bundle):
    """Retain all validated obligation hashes without duplicating manifest content."""
    planning = bundle["planning"]
    return {"schema": BUNDLE_PROJECTION, "sha256": bundle["sha256"],
            "validated_bundle_sha256": digest(bundle),
            "obligation_basis": copy.deepcopy(bundle["obligation_basis"]),
            "source_count": bundle["source_count"], "obligation_count": bundle["obligation_count"],
            "collections": {
                "coverage": {"sha256": digest(bundle["coverage"]), "count": len(bundle["coverage"])},
                "paths": {"sha256": digest(bundle["paths"]), "count": len(bundle["paths"])},
                "planning": {"sha256": digest(planning),
                             "source_count": len(planning["sources"]) if planning is not None else 0,
                             "phase_count": len(planning["phases"]) if planning is not None else 0},
            }}


def declaration(run, coordinator, path):
    from project_specs_lib.source_bundle import read_source, relative_path
    from workflow_program import _verify_inputs, accepted
    value = private_record(run, path, "context")
    require(set(value) == {"schema", "files", "next_manifest", "reason"}
            and value["schema"] == DECLARATION and isinstance(value["files"], list)
            and 1 <= len(value["files"]) <= 16
            and all(isinstance(name, str) for name in value["files"])
            and len(set(value["files"])) == len(value["files"])
            and isinstance(value["reason"], str) and 0 < len(value["reason"].strip()) <= 2048,
            "source revision declaration is invalid")
    _owner, latest, snapshot = accepted(run)
    _index_flags(Path(coordinator["integration_worktree"]))
    inputs = snapshot["inputs"]
    require(inputs is not None, "source revision requires accepted document inputs")
    project = Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
    verified = _verify_inputs(run, project, inputs)
    manifest = json.loads(read_source(project, inputs["manifest"]))
    sources = {row["path"]: row for row in manifest["sources"]}
    for name in value["files"]:
        relative_path(name)
        require(name in sources and sources[name]["authority"] == "normative"
                and sources[name]["role"] == "contract"
                and name.startswith("docs/contracts/") and name != inputs["manifest"]
                and Path(name).suffix in {".json", ".yaml", ".yml", ".md"},
                "source revision selects an unadmitted contract")
    next_manifest = value["next_manifest"]
    relative_path(next_manifest)
    require(next_manifest.startswith("docs/contracts/") and next_manifest.endswith(".json")
            and next_manifest not in verified["bundle"]["paths"]
            and not (project / next_manifest).exists() and not (project / next_manifest).is_symlink(),
            "source revision requires a distinct new manifest")
    return {"declaration": value, "declaration_path": str(Path(path).absolute()),
            "declaration_sha256": digest(value), "objective": latest,
            "inputs": inputs, "bundle": _bundle_projection(verified["bundle"]),
            "program_sha256": digest(verified["definition"]),
            "files": {name: file_record(project, name) for name in sorted(value["files"])}}


def source_revision_eligibility(run, execution, assignment, receipt_sha, declaration_path,
                                session, *, helper_review=None, admitted=None):
    """Observe current stopped inputs; never retire a task or adopt helpers."""
    from workflow_source_obligations import inherited_verification_eligibility
    from workflow_support_revision import stopped_failure_context
    _state, _blocked, stopped = stopped_failure_context(
        run, execution, assignment, receipt_sha, session, review_path=helper_review)
    coordinator = engine._load_coordinator(run, execution)
    source = declaration(run, coordinator, declaration_path)
    value = {"schema": ELIGIBILITY, "execution_id": execution,
             "stopped_context": stopped, "source": source,
             "inherited_verification": inherited_verification_eligibility(run, execution)}
    require(len(stable(value)) <= 4 * 1024 * 1024,
            "source revision proof exceeds private record bound")
    require(admitted is None or value == admitted, "source eligibility changed")
    return value


def validate_replacement(run, coordinator, prepared):
    """Validate the new bundle without rereading old sources as current inputs."""
    from project_specs_lib.source_bundle import read_source, validate_bundle
    from workflow_program import validate_definition
    project = Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
    from workflow_source_amendment import effective_source, verify_authored_replacement
    source, amendment = effective_source(run, coordinator, prepared)
    if amendment is not None:
        verify_authored_replacement(run, coordinator, prepared, amendment)
    old_inputs = source["inputs"]
    old_bytes = read_source(project, old_inputs["manifest"])
    require(hashlib.sha256(old_bytes).hexdigest() == old_inputs["manifest_sha256"],
            "original manifest changed")
    original = json.loads(old_bytes)
    next_name = source["declaration"]["next_manifest"]
    next_bytes = read_source(project, next_name)
    next_hash = hashlib.sha256(next_bytes).hexdigest()
    bundle = validate_bundle(project, next_name, next_hash)
    replacement = json.loads(next_bytes)
    expected = copy.deepcopy(original)
    selected = set(source["files"])
    changed = set()
    for row in expected["sources"]:
        if row["path"] in selected:
            after = file_record(project, row["path"])
            require(after["mode"] == source["files"][row["path"]]["mode"],
                    "source contract executable mode changed")
            if after["sha256"] != row["sha256"]:
                changed.add(row["path"])
            row["sha256"] = after["sha256"]
    require(changed and replacement == expected,
            "source revision changed inventory, identifiers, coverage, planning or undeclared inputs")
    definition = read(run / "program" / (old_inputs["program_sha256"] + ".json"))
    require(digest(definition) == old_inputs["program_sha256"] == source["program_sha256"],
            "source revision program changed")
    validate_definition(definition, bundle["coverage"], bundle["planning"])
    old_basis = source["bundle"]["obligation_basis"]
    affected = {key for key, value in bundle["obligation_basis"].items() if old_basis.get(key) != value}
    from workflow_delivery import completion_admission, verify_completion
    from workflow_delivery_admission import verify_receipt
    for path in (run / "delivery").glob("*/completion.json"):
        completed = verify_completion(run, read(path))
        receipt = verify_receipt(run, completion_admission(completed), current=False)
        require(not affected.intersection(receipt["criteria"]),
                "source revision changes an already-delivered obligation basis")
    return {"inputs": {"manifest": next_name, "manifest_sha256": next_hash,
                       "program_sha256": old_inputs["program_sha256"]},
            "bundle": _bundle_projection(bundle), "changed_sources": sorted(changed),
            "affected_obligations": sorted(affected)}


def allowed_paths(run, coordinator, prepared, *, pending=False):
    from workflow_source_amendment import effective_source
    source, amendment = effective_source(run, coordinator, prepared)
    scope = Path(coordinator["project_scope"])
    names = {*source["files"], source["declaration"]["next_manifest"],
             "docs/requirements.md", "docs/design.md"}
    if pending and amendment is not None:
        names.add(prepared["source"]["source"]["declaration"]["next_manifest"])
    return {(scope / name).as_posix() for name in names}


def verify_prepared_source(run, execution, coordinator, prepared):
    """Replay frozen preimages, never treat deliberately edited inputs as old inputs."""
    from workflow_revision import _raw_git
    source = prepared["source"]["source"]
    require(prepared["source"]["schema"] == ELIGIBILITY
            and prepared["source"]["execution_id"] == execution
            and source["objective"]["sha256"] == prepared["objective_sha256"],
            "prepared source objective changed")
    value = private_record(run, source["declaration_path"], "context")
    require(value == source["declaration"] and digest(value) == source["declaration_sha256"],
            "source declaration changed")
    integration = Path(coordinator["integration_worktree"])
    _index_flags(integration)
    scope = Path(coordinator["project_scope"])
    preimages = {**{name: row["sha256"] for name, row in source["files"].items()},
                 source["inputs"]["manifest"]: source["inputs"]["manifest_sha256"]}
    for name, sha in preimages.items():
        content = _raw_git(integration, "show", prepared["parent"] + ":" + (scope / name).as_posix())
        require(hashlib.sha256(content).hexdigest() == sha, "source Git preimage changed")
    if prepared.get("helper_adoption") is not None:
        adoption = prepared["helper_adoption"]
        require(private_record(run, adoption["review_path"], "context") == adoption["review"],
                "source helper review changed")
        from workflow_support_revision import _candidate
        writer = prepared["writers"][0]
        assignment = read(engine.assignment_path(run, execution, prepared["wave_id"], writer["task_id"]))
        require(assignment["assignment_digest"] == adoption["assignment_digest"]
                and _candidate(coordinator, assignment)["worker"] == adoption["candidate"]["worker"],
                "source revision retained candidate changed")


def _save(path, value):
    from workflow_revision import _save as save
    engine._reject_sensitive_evidence(json.dumps(value, sort_keys=True))
    require(len(stable({**value, "sha256": "0" * 64})) <= 4 * 1024 * 1024,
            "source revision receipt exceeds private bound")
    return save(path, value)


def verify_objective_revision(run, previous, revision, snapshot):
    """Validate typed metadata using immutable journals, without recursive run reads."""
    from workflow_revision import _directory, _read
    ref = revision["source_revision"]
    require(previous is not None and isinstance(ref, dict)
            and set(ref) == {"execution_id", "revision_id", "commit_sha256"},
            "source objective metadata is invalid")
    location = _directory(run, ref["execution_id"], ref["revision_id"], "source")
    prepared = _read(location / "prepare.json", "workflow/source-revision-prepare-v1")
    intent = _read(location / "commit.json", "workflow/source-revision-commit-v1")
    old = read(run / previous["snapshot"])
    require(prepared["execution_id"] == ref["execution_id"]
            and prepared["objective_sha256"] == previous["sha256"]
            and prepared["sha256"] == intent["prepare_sha256"]
            and ref["commit_sha256"] == intent["sha256"]
            and snapshot == {**old, "inputs": intent["replacement"]["inputs"]}
            and revision["revision"] == intent["objective_target"]["revision"]
            and revision["sha256"] == intent["objective_target"]["sha256"],
            "source objective transition differs from its frozen journal")
    from workflow_source_amendment import verify_journal_amendment
    verify_journal_amendment(run, prepared, intent)


def _accept_objective(run, objective, prepared, intent):
    from workflow_objectives import _revision
    current = objective["revisions"][-1]
    target = intent["objective_target"]
    metadata = {"execution_id": prepared["execution_id"], "revision_id": prepared["revision_id"],
                "commit_sha256": intent["sha256"]}
    if current["sha256"] == target["sha256"]:
        require(current["revision"] == target["revision"] and current.get("source_revision") == metadata,
                "source objective replay has foreign metadata")
        verify_objective_revision(run, objective["revisions"][-2], current, read(run / current["snapshot"]))
        return current
    require(current["sha256"] == prepared["objective_sha256"]
            and target["revision"] == f"r{len(objective['revisions']) + 1:04d}",
            "source objective compare-and-swap lost its predecessor")
    snapshot = {**read(run / current["snapshot"]), "inputs": intent["replacement"]["inputs"]}
    require(digest(snapshot) == target["sha256"], "source objective target changed")
    _revision(run, objective, snapshot, source_revision=metadata)
    return objective["revisions"][-1]


def _review(run, execution, coordinator, prepared, operation, path):
    from project_specs_lib.transaction import read_spec_publication
    from workflow_revision import _specs
    from workflow_factory_source import target
    publication_coordinator = target(coordinator, prepared)
    project, after = _specs(publication_coordinator)
    attestation = read_spec_publication(project, operation)
    factory_source = prepared.get("factory_source")
    publication_parent = factory_source["aggregate_head"] if factory_source else prepared["parent"]
    publication_basis = None if factory_source else prepared["basis_sha256"]
    require(attestation["git_head"] == publication_parent
            and attestation["before"] == prepared["before"] and attestation["after"] == after
            and after != prepared["before"]
            and attestation["workflow_identity"] == {"objective_sha256": prepared["objective_sha256"],
                                                      "basis_sha256": publication_basis},
            "source semantic publication differs from prepared authority")
    replacement = validate_replacement(run, publication_coordinator, prepared)
    value = private_record(run, path, "context")
    from workflow_source_amendment import effective_source
    source, amendment = effective_source(run, coordinator, prepared)
    before = {**source["files"],
              **{"docs/" + name + ".md": {"sha256": sha, "mode": "100644"}
                 for name, sha in prepared["before"].items()},
              source["declaration"]["next_manifest"]: None}
    files = {name: {"before": previous, "after": file_record(project, name)}
             for name, previous in before.items()}
    keys = {"schema", "execution_id", "revision_id", "prepare_sha256", "publication_id", "files", "reviews"}
    if amendment is not None:
        keys.add("validation_observation")
    require(set(value) == keys
            and value["schema"] == REVIEW and value["execution_id"] == execution
            and value["revision_id"] == prepared["revision_id"]
            and value["prepare_sha256"] == prepared["sha256"]
            and value["publication_id"] == operation and value["files"] == files
            and isinstance(value["reviews"], dict)
            and set(value["reviews"]) == {"contract_consistency", "security", "coverage"}
            and all(isinstance(v, str) and 0 < len(v.strip()) <= 4096 for v in value["reviews"].values())
            and all(v["after"]["mode"] == (v["before"]["mode"] if v["before"] else "100644")
                    for v in files.values()), "source review must bind exact files, modes and semantic reviews")
    if amendment is not None:
        from workflow_source_amendment import verify_validation
        replacement["amendment_sha256"] = amendment["sha256"]
        replacement["amendment_validation"] = verify_validation(run, execution, amendment, value["validation_observation"])
    return value, attestation, after, replacement


def seal_source_revision(run, execution, revision_id, publication_operation_id, review_path, message, session):
    """Journal one direct-child source commit and one input-only objective revision."""
    from workflow_objectives import (
        _writers_quiescent,
        authorize_coordinator,
        check_dispatch,
    )
    from workflow_publication import _basis
    from workflow_reconcile import validate_retained_wave
    from workflow_resources import require_released
    from workflow_revision import (
        _authority,
        _changed_paths,
        _checkout,
        _directory,
        _finish,
        _git,
        _history_key,
        _raw_git,
        _read,
        _verify_prepared,
    )
    from workflow_validation import require_quiescent
    with engine._execution_transition_lock(run, execution):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "source")
        require_quiescent(run, execution)
        _owner, objective = authorize_coordinator(run, session)
        check_dispatch(run)
        require(isinstance(message, str) and message.strip() and "\n" not in message and "\r" not in message,
                "source seal needs one nonempty commit subject")
        engine._reject_sensitive_evidence(message)
        location = _directory(run, execution, revision_id, "source")
        prepared = _read(location / "prepare.json", "workflow/source-revision-prepare-v1")
        sealed_path = location / "sealed.json"
        authority = _authority(run, execution, prepared["authority"]["classification_id"], revision_id,
                               "source", active=not sealed_path.exists())
        _verify_prepared(run, execution, prepared, authority)
        coordinator = engine._load_coordinator(run, execution)
        integration = Path(coordinator["integration_worktree"])
        _checkout(run, execution, coordinator, strict=False)
        _writers_quiescent(run)
        require_released(run)
        validate_retained_wave(run, execution, read(engine.wave_path(run, execution, prepared["wave_id"])))
        review, publication, after, replacement = _review(
            run, execution, coordinator, prepared, publication_operation_id, review_path)
        from workflow_factory_source import commit_aggregate
        aggregate = commit_aggregate(run, execution, coordinator, prepared, review, message)
        current = engine.head(integration)
        old = prepared["source"]["source"]["objective"]
        snapshot = {**read(run / old["snapshot"]), "inputs": replacement["inputs"]}
        target = {"revision": f"r{int(old['revision'][1:]) + 1:04d}", "sha256": digest(snapshot)}
        binding = {"schema": "workflow/source-revision-commit-v1", "execution_id": execution,
                   "revision_id": revision_id, "parent": prepared["parent"], "message": message,
                   "prepare_sha256": prepared["sha256"], "publication_sha256": digest(publication),
                   "review_sha256": digest(review), "replacement": replacement, "objective_target": target,
                   **({"factory_aggregate": aggregate} if aggregate is not None else {})}
        require(objective["revisions"][-1]["sha256"] in {old["sha256"], target["sha256"]},
                "source seal objective advanced outside its transaction")
        if sealed_path.exists():
            sealed = _read(sealed_path, "workflow/source-revision-sealed-v1")
            intent = _read(location / "commit.json", "workflow/source-revision-commit-v1")
            require(all(intent.get(k) == v for k, v in binding.items())
                    and sealed["commit_sha256"] == intent["sha256"] and sealed["head"] == current
                    and sealed["objective"] == objective["revisions"][-1]
                    and (coordinator.get("source_revision_id") == revision_id
                         or sealed["sha256"] in coordinator.get(_history_key("source"), [])),
                    "source sealed replay changed")
        else:
            require(coordinator["status"] == "source_revision_pending"
                    and coordinator.get("source_revision_id") == revision_id
                    and coordinator["integration_head"] in {prepared["parent"], current}
                    and _basis(run, execution) == prepared["basis_sha256"],
                    "source seal requires its exact pending execution")
            if current == prepared["parent"]:
                require(objective["revisions"][-1] == old, "objective advanced before source commit")
                allowed = allowed_paths(run, coordinator, prepared)
                require(_changed_paths(integration, current) <= allowed_paths(run, coordinator, prepared, pending=True),
                        "unrelated files prevent source seal")
                _git(integration, "add", "-A")
                staged = set(filter(None, _raw_git(integration, "diff", "--cached", "--no-renames",
                                                  "--name-only", "-z").decode().split("\0")))
                require(staged and staged <= allowed, "source index contains unrelated files")
                _reviewed_git_files(integration, coordinator["project_scope"], review["files"])
                require(_review(run, execution, coordinator, prepared, publication_operation_id, review_path)
                        == (review, publication, after, replacement), "source review changed before commit")
                intent = _save(location / "commit.json", {**binding, "tree": _git(integration, "write-tree")})
                _git(integration, "commit", "-m", message)
                current = engine.head(integration)
            else:
                intent = _read(location / "commit.json", "workflow/source-revision-commit-v1")
                require(all(intent.get(k) == v for k, v in binding.items()), "source commit replay changed")
            sealed = None
        require(_git(integration, "rev-list", "--parents", "-n", "1", current).split() == [current, prepared["parent"]]
                and _git(integration, "show", "-s", "--format=%s", current) == message
                and _git(integration, "rev-parse", current + "^{tree}") == intent["tree"]
                and engine.clean(integration), "source commit is not its journaled clean direct child")
        _reviewed_git_files(integration, coordinator["project_scope"], review["files"], tree=current)
        # The pending status fences all execution while canonical current-input readers
        # advance together. Both writes are replayable only from this exact journal.
        coordinator["integration_head"] = current
        engine._save_coordinator(run, execution, coordinator)
        latest = _accept_objective(run, objective, prepared, intent)
        from workflow_program import admit
        definition = read(run / "program" / (replacement["inputs"]["program_sha256"] + ".json"))
        admit(run, definition, execution_id=None if aggregate is not None else execution)
        from workflow_source_obligations import publish_carry
        carry = publish_carry(run, execution, prepared, intent, current, latest)
        if sealed is None:
            sealed = _save(sealed_path, {**binding, "schema": "workflow/source-revision-sealed-v1",
                                        "head": current, "tree": intent["tree"], "after": after,
                                        "commit_sha256": intent["sha256"], "objective": latest,
                                        "carry_sha256": carry["sha256"]})
        require(sealed["carry_sha256"] == carry["sha256"], "source carry replay changed")
        _finish(run, execution, coordinator, sealed, "source")
        from workflow_factory_source import finish as finish_factory_source
        finish_factory_source(run, execution, coordinator, prepared, sealed, session)
        return sealed
