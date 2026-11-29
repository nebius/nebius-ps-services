"""One immutable, counted amendment of an authored source transaction."""

import copy
import hashlib
import json
import os
import re
import stat
from pathlib import Path

import workflow_execution as engine
import workflow_pending_source as pending
import workflow_source_revision as source
from workflow_state import WorkflowError, digest, read

DECLARATION = "workflow/source-amendment-declaration-v1"
CONTEXT = "workflow/authored-source-context-v1"
AMENDMENT = "workflow/source-amendment-v1"


def require(condition, message):
    if not condition:
        raise WorkflowError("SOURCE_AMENDMENT_INVALID", message)


def _authority(run, execution, classification, dispatch, *, active=True):
    from workflow_support_revision import _repair_owner
    owner = _repair_owner()
    try:
        return owner.prepared_authored_source_authority(
            run, execution, classification, dispatch, require_active=active)
    except owner.RepairControlError as error:
        raise WorkflowError(error.code, str(error)) from error


def _path(run, execution, prepared):
    from workflow_revision import _directory
    return _directory(run, execution, prepared["revision_id"], "source") / "amendment.json"


def _json(data, *, maximum=4 * 1024 * 1024):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate source metadata member")
            result[key] = value
        return result

    def constant(_value):
        raise ValueError("nonfinite JSON")

    require(len(data) <= maximum, "source metadata exceeds byte bound")
    try:
        value = json.loads(data, object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise WorkflowError("SOURCE_AMENDMENT_INVALID", "invalid bounded source JSON") from error
    require(isinstance(value, dict), "source metadata must be an object")
    return value


def _leaf(value, pointer):
    # RFC 6901: decode ~1 before ~0; only existing, uniquely named values.
    require(isinstance(pointer, str) and pointer.startswith("/") and len(pointer) <= 1024
            and not re.search(r"~(?![01])", pointer), "invalid metadata pointer")
    tokens = [part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/")]
    require(len(tokens) <= 32, "metadata pointer is too deep")
    parent, key = None, None
    for token in tokens:
        parent = value
        if isinstance(parent, list):
            require(bool(re.fullmatch(r"0|[1-9][0-9]{0,8}", token)), "invalid metadata array index")
            key = int(token)
            require(key < len(parent), "metadata array index is absent")
        else:
            require(isinstance(parent, dict) and token in parent, "metadata member is absent")
            key = token
        value = parent[key]
    require(isinstance(value, str) and source.HASH.fullmatch(value), "metadata target is not a SHA256 leaf")
    return parent, key


def _preimage(coordinator, prepared, name):
    from workflow_revision import _raw_git
    relative = (Path(coordinator["project_scope"]) / name).as_posix()
    return _raw_git(Path(coordinator["integration_worktree"]), "show", prepared["parent"] + ":" + relative)


def _candidate_copy(run, reference):
    from project_specs_lib.source_bundle import read_source, relative_path
    require(isinstance(reference, dict) and set(reference) == {"reference", "sha256"}, "invalid candidate copy reference")
    name = reference["reference"]
    relative_path(name)
    require(name.startswith("context/") and isinstance(reference["sha256"], str)
            and source.HASH.fullmatch(reference["sha256"]), "candidate copy escaped private context")
    path = run / name
    before = path.lstat()
    require(before.st_uid == os.getuid() and stat.S_IMODE(before.st_mode) == 0o600, "candidate copy is not private")
    content = read_source(run, name)
    after = path.lstat()
    fields = ("st_dev", "st_ino", "st_mode", "st_uid", "st_size", "st_mtime_ns", "st_ctime_ns")
    require(all(getattr(before, key) == getattr(after, key) for key in fields)
            and hashlib.sha256(content).hexdigest() == reference["sha256"], "candidate copy changed")
    return content


def _maintained_leaf(document, pointer, source_name):
    parent, key = _leaf(document, pointer)
    active = bool(re.fullmatch(r"/(files|alignment_additions)/(0|[1-9][0-9]{0,8})/active_sha256", pointer))
    canonical = "/canonical_pair/" + source_name.replace("~", "~0").replace("/", "~1")
    require(active and isinstance(parent, dict) and "docs/" + str(parent.get("active")) == source_name
            or pointer == canonical and source_name in {"docs/requirements.md", "docs/design.md"},
            "metadata pointer is not a maintained active digest")
    return parent, key


def _definition(run, coordinator, prepared, path):
    from project_specs_lib.source_bundle import relative_path
    value = source.private_record(run, path, "context")
    require(set(value) == {"schema", "revision_id", "prepare_sha256", "publication_id", "next_manifest", "metadata", "reason", "obsolete_manifest_copy"}
            and value["schema"] == DECLARATION and value["revision_id"] == prepared["revision_id"]
            and value["prepare_sha256"] == prepared["sha256"]
            and isinstance(value["publication_id"], str) and 0 < len(value["publication_id"]) <= 256
            and isinstance(value["reason"], str) and 0 < len(value["reason"].strip()) <= 2048,
            "source amendment declaration is malformed or foreign")
    original = prepared["source"]["source"]
    _candidate_copy(run, value["obsolete_manifest_copy"])
    manifest_name = original["inputs"]["manifest"]
    target = value["next_manifest"]
    relative_path(target)
    require(manifest_name.startswith("docs/contracts/design-extractions/")
            and Path(target).parent == Path(manifest_name).parent and target.endswith(".json")
            and target not in {manifest_name, original["declaration"]["next_manifest"]},
            "amended manifest must be a fresh sibling in the admitted extraction namespace")
    manifest = _json(_preimage(coordinator, prepared, manifest_name), maximum=8 * 1024 * 1024)
    rows = {row["path"]: row for row in manifest["sources"]}
    require(target not in rows, "amended manifest would replace an admitted source")
    metadata = value["metadata"]
    require(isinstance(metadata, dict) and set(metadata) == {"path", "digests"}, "invalid metadata amendment")
    name = metadata["path"]
    relative_path(name)
    row = rows.get(name, {})
    require(name.startswith("docs/reports/") and name.endswith(".json")
            and row.get("authority") == "informative" and row.get("role") == "context"
            and row.get("ids") == [] and row.get("references") == [] and row.get("id_field") is None,
            "amendment metadata must be admitted identifier-free informative JSON")
    before = _preimage(coordinator, prepared, name)
    require(hashlib.sha256(before).hexdigest() == row["sha256"], "metadata Git preimage differs from admitted source")
    source._reviewed_git_files(Path(coordinator["integration_worktree"]), coordinator["project_scope"],
                               {name: {"after": {"sha256": row["sha256"], "mode": "100644"}}}, tree=prepared["parent"])
    document = _json(before)
    leaves = metadata["digests"]
    require(isinstance(leaves, list) and 1 <= len(leaves) <= 18, "metadata digest mapping exceeds scope")
    allowed = {*original["files"], "docs/requirements.md", "docs/design.md"}
    seen = set()
    for leaf in leaves:
        require(isinstance(leaf, dict) and set(leaf) == {"pointer", "source"}
                and isinstance(leaf["source"], str) and leaf["source"] in allowed,
                "metadata digest is outside selected authored inputs")
        parent, key = _maintained_leaf(document, leaf["pointer"], leaf["source"])
        require(leaf["pointer"] not in seen
                and parent[key] == hashlib.sha256(_preimage(coordinator, prepared, leaf["source"])).hexdigest(),
                "metadata leaf is duplicate or not an original source digest")
        seen.add(leaf["pointer"])
    return value


def _publication(coordinator, prepared, operation):
    from project_specs_lib.transaction import read_spec_publication
    from workflow_revision import _specs
    project, after = _specs(coordinator)
    publication = read_spec_publication(project, operation)
    require(publication["git_head"] == prepared["parent"] and publication["before"] == prepared["before"]
            and publication["after"] == after and after != prepared["before"]
            and publication["workflow_identity"] == {"objective_sha256": prepared["objective_sha256"],
                                                      "basis_sha256": prepared["basis_sha256"]},
            "authored source publication is not the exact prepared semantic transaction")
    return publication


def _record(run, execution, prepared, identities):
    """Replay immutable authority without reading current authored contents."""
    from workflow_revision import _read
    path = _path(run, execution, prepared)
    if not path.exists() and not path.is_symlink():
        return None
    receipt = pending._bounded(_read(path, AMENDMENT))
    context = receipt["context"]
    require(set(receipt) == {"schema", "execution_id", "revision_id", "prepare_sha256", "context", "authority", "sha256"}
            and receipt["execution_id"] == execution and receipt["revision_id"] == prepared["revision_id"]
            and receipt["prepare_sha256"] == prepared["sha256"]
            and all(context.get(key) == value for key, value in {**pending._static(prepared), "schema": CONTEXT}.items())
            and context["identities_before"] == identities, "source amendment lineage changed")
    coordinator = engine._load_coordinator(run, execution)
    reference = context["amendment"]
    declaration = _definition(run, coordinator, prepared, run / reference["reference"])
    require(digest(declaration) == reference["sha256"], "immutable amendment declaration changed")
    if context["helper_review"] is not None:
        helper = context["helper_review"]
        review, delta = pending._review(run, prepared, identities, context["identities"],
                                      run / helper["reference"], context["previous_adoption_sha256"])
        require(digest(review) == helper["sha256"] and delta == context["helper_delta"], "amendment helper review changed")
    else:
        require(not context["helper_delta"] and context["identities"] == identities, "unreviewed amendment helper delta")
    authority = _authority(run, execution, receipt["authority"]["classification_id"],
                           receipt["authority"]["dispatch_id"], active=False)
    require(authority["authored_source_context"] == context
            and {key: value for key, value in authority.items() if key != "authored_source_context"} == receipt["authority"],
            "source amendment counted provenance changed")
    return receipt


def effective_identities(run, execution, prepared, identities):
    receipt = _record(run, execution, prepared, identities)
    return receipt["context"]["identities"] if receipt else identities


def reviewed_identities(run, execution, coordinator, prepared, identities, review_path):
    # Non-helper fields are verified from prepared Git inputs by the surrounding
    # pending-source reader; recomputing them from authored files would be wrong.
    from workflow_impact import _identity_files
    basis = read(run / "bases" / execution / (prepared["basis_sha256"] + ".json"))
    target = _identity_files(Path(coordinator["selected_project_root"]), owner=basis["owner"],
                             task_policy=basis.get("task_acceptance_policy"))
    _before, receipts = pending.effective_identities(run, execution, prepared,
                                                    pending._original_identities(run, execution, prepared))
    previous = receipts[-1]["sha256"] if receipts else None
    pending._review(run, prepared, identities, target, review_path, previous)
    return target


def authored_source_context(run, execution, session, amendment_path, *, helper_review=None, admitted=None):
    """Normalize the external spec owner's refusal without weakening its guards."""
    from project_specs_lib.contracts import ProjectSpecError
    try:
        return _authored_source_context(run, execution, session, amendment_path,
                                       helper_review=helper_review, admitted=admitted)
    except ProjectSpecError as error:
        raise WorkflowError(error.code, str(error)) from error


def _authored_source_context(run, execution, session, amendment_path, *, helper_review=None, admitted=None):
    """Observe authored unsealed source; diagnostic proof grants no effect authority."""
    from workflow_objectives import authorize_coordinator
    from workflow_revision import _directory, _observe_pending_revision, _read
    from workflow_validation import require_quiescent
    authorize_coordinator(run, session, owner="agentic-sdlc")
    require_quiescent(run, execution)
    coordinator = engine._load_coordinator(run, execution)
    require(coordinator["status"] == "source_revision_pending", "source is not pending")
    directory = _directory(run, execution, coordinator["source_revision_id"], "source")
    prepared = _read(directory / "prepare.json", "workflow/source-revision-prepare-v1")
    require(not any((directory / name).exists() or (directory / name).is_symlink()
                    for name in ("commit.json", "sealed.json", "carry.json")), "source commit already started")
    before, receipts = pending.effective_identities(run, execution, prepared,
                                                   pending._original_identities(run, execution, prepared))
    existing = _record(run, execution, prepared, before)
    adopted = existing is not None and admitted == existing["context"]
    require(existing is None or adopted, "authored source already has an amendment")
    observed = _observe_pending_revision(run, execution, historical=True,
                                         authored_review=None if adopted else helper_review)
    require(observed == prepared, "authored prepare changed during observation")
    declaration = _definition(run, coordinator, prepared, amendment_path)
    project = Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
    publication = _publication(coordinator, prepared, declaration["publication_id"])
    names = {*prepared["source"]["source"]["files"], "docs/requirements.md", "docs/design.md",
             prepared["source"]["source"]["declaration"]["next_manifest"], declaration["metadata"]["path"]}
    authored = {name: source.file_record(project, name) for name in sorted(names)}
    obsolete = prepared["source"]["source"]["declaration"]["next_manifest"]
    require(authored[obsolete]["sha256"] == declaration["obsolete_manifest_copy"]["sha256"],
            "private candidate copy differs from frozen obsolete manifest")
    # The amendment itself writes no files; its exact diagnostic remains live
    # only until specification authority starts the separate authored correction.
    if adopted:
        require(authored == admitted["authored_files"] and digest(publication) == admitted["publication_sha256"]
                and digest(declaration) == admitted["amendment"]["sha256"], "adopted authored evidence changed")
        return copy.deepcopy(admitted)
    source.validate_replacement(run, coordinator, prepared)
    destination = project / declaration["next_manifest"]
    require(not destination.exists() and not destination.is_symlink(), "amended manifest already exists")
    metadata = declaration["metadata"]["path"]
    require(authored[metadata]["sha256"] == hashlib.sha256(_preimage(coordinator, prepared, metadata)).hexdigest()
            and authored[metadata]["mode"] == "100644", "metadata changed before amendment")
    after, review, delta = before, None, {}
    previous = receipts[-1]["sha256"] if receipts else None
    if helper_review is not None:
        after = reviewed_identities(run, execution, coordinator, prepared, before, helper_review)
        value, delta = pending._review(run, prepared, before, after, helper_review, previous)
        review = {"reference": Path(helper_review).absolute().relative_to(run).as_posix(), "sha256": digest(value)}
    context = pending._bounded({**pending._static(prepared), "schema": CONTEXT,
        "obsolete_manifest": prepared["source"]["source"]["declaration"]["next_manifest"],
        "authored_files": authored, "publication_sha256": digest(publication),
        "amendment": {"reference": Path(amendment_path).absolute().relative_to(run).as_posix(), "sha256": digest(declaration)},
        "identities_before": before, "identities": after, "previous_adoption_sha256": previous,
        "helper_review": review, "helper_delta": delta})
    require(admitted is None or admitted == context, "authored diagnostic changed")
    return context


def amend_prepared_source(run, execution, classification_id, dispatch_id, session):
    """Append exact counted authority; never edit product, preparation or basis."""
    from workflow_objectives import authorize_coordinator
    from workflow_revision import _directory, _read
    from workflow_support_revision import _repair_owner
    run = run.absolute()
    owner = _repair_owner()
    with engine._execution_transition_lock(run, execution), owner._transition_lock(run, execution):
        authorize_coordinator(run, session, owner="agentic-sdlc")
        authority = _authority(run, execution, classification_id, dispatch_id)
        context = authority["authored_source_context"]
        authored_source_context(run, execution, session, run / context["amendment"]["reference"],
                                helper_review=run / context["helper_review"]["reference"] if context["helper_review"] else None,
                                admitted=context)
        directory = _directory(run, execution, context["revision_id"], "source")
        prepared = _read(directory / "prepare.json", "workflow/source-revision-prepare-v1")
        return source._save(_path(run, execution, prepared), {"schema": AMENDMENT, "execution_id": execution,
            "revision_id": prepared["revision_id"], "prepare_sha256": prepared["sha256"], "context": context,
            "authority": {key: value for key, value in authority.items() if key != "authored_source_context"}})


def effective_source(run, coordinator, prepared):
    """Project the one admitted scope; do not rewrite the original preparation."""
    execution = prepared["execution_id"]
    identities, _receipts = pending.effective_identities(run, execution, prepared,
                                                        pending._original_identities(run, execution, prepared))
    receipt = _record(run, execution, prepared, identities)
    original = prepared["source"]["source"]
    if receipt is None:
        return original, None
    context = receipt["context"]
    declaration = _definition(run, coordinator, prepared, run / context["amendment"]["reference"])
    result = copy.deepcopy(original)
    result["declaration"]["next_manifest"] = declaration["next_manifest"]
    name = declaration["metadata"]["path"]
    result["files"][name] = context["authored_files"][name]
    return result, receipt


def metadata_value(run, coordinator, prepared, receipt):
    """Derive the sole permitted metadata value from immutable authored inputs."""
    context = receipt["context"]
    declaration = _definition(run, coordinator, prepared, run / context["amendment"]["reference"])
    value = _json(_preimage(coordinator, prepared, declaration["metadata"]["path"]))
    for row in declaration["metadata"]["digests"]:
        parent, key = _maintained_leaf(value, row["pointer"], row["source"])
        parent[key] = context["authored_files"][row["source"]]["sha256"]
    return value


def verify_authored_replacement(run, coordinator, prepared, receipt):
    """Freeze authored contracts/pair and permit only derived metadata/manifest."""
    from project_specs_lib.source_bundle import read_source
    context = receipt["context"]
    original = prepared["source"]["source"]
    declaration = _definition(run, coordinator, prepared, run / context["amendment"]["reference"])
    project = Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
    for name in {*original["files"], "docs/requirements.md", "docs/design.md"}:
        require(source.file_record(project, name) == context["authored_files"][name], "frozen authored source changed")
    obsolete = project / original["declaration"]["next_manifest"]
    require(not obsolete.exists() and not obsolete.is_symlink(), "obsolete manifest candidate must be retained privately, not sealed")
    require(digest(_json(read_source(project, declaration["metadata"]["path"])))
            == digest(metadata_value(run, coordinator, prepared, receipt)),
            "metadata changes exceed derived digest fields")
    require(digest(_publication(coordinator, prepared, declaration["publication_id"])) == context["publication_sha256"],
            "original semantic publication changed")


def verify_validation(run, execution, receipt, observation_path):
    from workflow_support_revision import _repair_owner
    owner = _repair_owner()
    try:
        return pending._bounded(owner.verify_authored_source_validation(
            run, execution, receipt["authority"]["classification_id"],
            receipt["authority"]["dispatch_id"], Path(observation_path)))
    except owner.RepairControlError as error:
        raise WorkflowError(error.code, str(error)) from error


def verify_journal_amendment(run, prepared, journal):
    """Require immutable amendment inventory without recursing into objective state."""
    from workflow_revision import _read
    path = _path(run, prepared["execution_id"], prepared)
    replacement = journal["replacement"]
    identity = replacement.get("amendment_sha256")
    if identity is None:
        require(not path.exists() and not path.is_symlink() and "amendment_validation" not in replacement,
                "source journal omitted its amendment")
        return
    receipt = pending._bounded(_read(path, AMENDMENT))
    context = receipt["context"]
    require(receipt["sha256"] == identity and receipt["prepare_sha256"] == prepared["sha256"]
            and receipt["execution_id"] == prepared["execution_id"]
            and receipt["revision_id"] == prepared["revision_id"]
            and all(context.get(key) == value for key, value in {**pending._static(prepared), "schema": CONTEXT}.items())
            and isinstance(replacement.get("amendment_validation"), dict),
            "source journal amendment binding changed")
    declaration = source.private_record(run, run / context["amendment"]["reference"], "context")
    require(digest(declaration) == context["amendment"]["sha256"]
            and declaration["next_manifest"] == replacement["inputs"]["manifest"],
            "source journal amendment declaration changed")
    _candidate_copy(run, declaration["obsolete_manifest_copy"])
    if context["helper_review"] is not None:
        reference = context["helper_review"]
        require(digest(source.private_record(run, run / reference["reference"], "context")) == reference["sha256"],
                "source journal helper review changed")
