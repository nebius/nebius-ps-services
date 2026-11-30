"""Read-only pending-source diagnosis and counted, immutable helper adoption."""

import copy
from pathlib import Path

import workflow_execution as engine
from workflow_state import WorkflowError, digest, read, stable

CONTEXT = "workflow/pending-source-context-v1"
REVIEW = "workflow/pending-source-helper-review-v1"
ADOPTION = "workflow/pending-source-helper-adoption-v1"


def require(condition, message):
    if not condition:
        raise WorkflowError("PENDING_SOURCE_INVALID", message)


def _root(run, execution, revision):
    from workflow_revision import _directory
    return _directory(run, execution, revision, "source") / "helper-adoptions"


def _authority(run, execution, classification_id, dispatch_id, *, active=True):
    from workflow_support_revision import _repair_owner
    owner = _repair_owner()
    try:
        return owner.prepared_pending_source_authority(
            run, execution, classification_id, dispatch_id, require_active=active)
    except owner.RepairControlError as error:
        raise WorkflowError(error.code, str(error)) from error


def _bounded(value):
    encoded = stable(value)
    require(len(encoded) <= 4 * 1024 * 1024, "pending source record exceeds private bound")
    engine._reject_sensitive_evidence(encoded.decode())
    return value


def _original_identities(run, execution, prepared):
    basis = read(run / "bases" / execution / (prepared["basis_sha256"] + ".json"))
    require(engine.canonical_digest(basis) == prepared["basis_sha256"], "prepared basis changed")
    adoption = prepared.get("helper_adoption")
    require(adoption is None or isinstance(adoption, dict) and isinstance(adoption.get("identities"), dict),
            "original helper adoption is malformed")
    return basis["identities"] if adoption is None else adoption["identities"]


def _review(run, prepared, before, after, path, previous):
    from workflow_source_revision import private_record
    from workflow_support_revision import _helper_delta
    value = private_record(run, path, "context")
    delta = _helper_delta({"identities": before}, {"identities": after})
    require(set(value) == {"schema", "revision_id", "prepare_sha256", "previous_adoption_sha256",
                           "files", "code_review", "security_review", "checks"}
            and value["schema"] == REVIEW and value["revision_id"] == prepared["revision_id"]
            and value["prepare_sha256"] == prepared["sha256"]
            and value["previous_adoption_sha256"] == previous and delta
            and value["files"] == delta and value["code_review"] == value["security_review"] == "passed"
            and isinstance(value["checks"], list) and value["checks"]
            and all(isinstance(row, dict) and set(row) == {"command", "outcome"}
                    and isinstance(row["command"], str) and 0 < len(row["command"]) <= 2048
                    and row["outcome"] == "passed" for row in value["checks"]),
            "pending helper review is incomplete, foreign or changed")
    return value, delta


def effective_identities(run, execution, prepared, original):
    """Validate the complete immutable adoption chain; grant no current authority."""
    from workflow_revision import _read
    location = _root(run, execution, prepared["revision_id"])
    if not location.exists() and not location.is_symlink():
        return original, []
    require(location.is_dir() and not location.is_symlink(), "pending helper inventory is unsafe")
    paths = sorted(location.iterdir())
    require(len(paths) <= 64 and all(path.name == f"{index:04d}.json"
            for index, path in enumerate(paths, 1)), "pending helper inventory is partial or foreign")
    identities, receipts, previous = original, [], None
    for path in paths:
        receipt = _bounded(_read(path, ADOPTION))
        context = receipt["context"]
        require(set(receipt) == {"schema", "execution_id", "revision_id", "prepare_sha256", "ordinal",
                                 "previous_sha256", "context", "authority", "sha256"}
                and receipt["execution_id"] == execution and receipt["revision_id"] == prepared["revision_id"]
                and receipt["prepare_sha256"] == prepared["sha256"]
                and receipt["ordinal"] == len(receipts) + 1 and receipt["previous_sha256"] == previous
                and context["schema"] == CONTEXT and context["prepare_sha256"] == prepared["sha256"]
                and context["revision_id"] == prepared["revision_id"]
                and context["execution_id"] == execution and context["authority"] == prepared["authority"]
                and context["identities_before"] == identities
                and context["previous_adoption_sha256"] == previous,
                "pending helper receipt lineage changed")
        reference = context["helper_review"]
        require(isinstance(reference, dict) and set(reference) == {"reference", "sha256"},
                "pending helper receipt lost its review")
        review, delta = _review(run, prepared, identities, context["identities"],
                               run / reference["reference"], previous)
        require(digest(review) == reference["sha256"] and delta == context["helper_delta"],
                "pending helper immutable review changed")
        authority = _authority(
            run, execution, receipt["authority"]["classification_id"],
            receipt["authority"]["dispatch_id"], active=False)
        require(authority["pending_source_context"] == context
                and {key: value for key, value in authority.items() if key != "pending_source_context"}
                == receipt["authority"], "pending helper counted provenance changed")
        identities, previous = context["identities"], receipt["sha256"]
        receipts.append(receipt)
    return identities, receipts


def reviewed_identities(run, execution, coordinator, prepared, identities, review_path):
    """Observe exact helper-only drift before adoption; callers still verify pending state."""
    from workflow_support_revision import _basis, _helper_delta
    original = read(run / "bases" / execution / (prepared["basis_sha256"] + ".json"))
    old = {**original, "identities": identities}
    new = _basis(run, execution, coordinator, original)
    _helper_delta(old, new)  # All non-identity inputs must remain equal.
    _effective, receipts = effective_identities(run, execution, prepared,
                                               _original_identities(run, execution, prepared))
    previous = receipts[-1]["sha256"] if receipts else None
    review, _delta = _review(run, prepared, identities, new["identities"], review_path, previous)
    return new["identities"], review


def _static(prepared):
    return {"schema": CONTEXT, "execution_id": prepared["execution_id"],
            "revision_id": prepared["revision_id"], "prepare_sha256": prepared["sha256"],
            "authority": prepared["authority"], "integration_commit": prepared["parent"],
            "fingerprints": prepared["authority"]["fingerprints"],
            "objective_sha256": prepared["objective_sha256"],
            "retained_sha256": digest({key: prepared[key] for key in
                                       ("writers", "retained_candidates", "blocked_result")})}


def pending_source_context(run, execution, session, *, helper_review=None, admitted=None):
    """Observe an unmodified, unsealed source transaction; caller owns live repair linkage."""
    from workflow_objectives import authorize_coordinator
    from workflow_revision import _directory, _observe_pending_revision, _read, _specs
    authorize_coordinator(run, session, owner="agentic-sdlc")
    coordinator = engine._load_coordinator(run, execution)
    require(coordinator["status"] == "source_revision_pending", "source revision is not pending")
    directory = _directory(run, execution, coordinator["source_revision_id"], "source")
    prepared = _read(directory / "prepare.json", "workflow/source-revision-prepare-v1")
    require(not any((directory / name).exists() or (directory / name).is_symlink()
                    for name in ("commit.json", "sealed.json", "carry.json"))
            and engine.clean(Path(coordinator["integration_worktree"]))
            and _specs(coordinator)[1] == prepared["before"],
            "pending draft diagnosis requires unchanged unpublished source")
    before, receipts = effective_identities(run, execution, prepared,
                                            _original_identities(run, execution, prepared))
    # An exact admitted diagnostic remains valid after its own immutable adoption.
    adopted = bool(admitted is not None and receipts and receipts[-1]["context"] == admitted)
    observed = _observe_pending_revision(run, execution, historical=True,
                                        diagnostic_review=None if adopted else helper_review)
    require(observed == prepared, "pending source changed during observation")
    if adopted:
        require(all(admitted.get(key) == value for key, value in _static(prepared).items())
                and admitted["identities"] == before, "adopted pending diagnostic changed")
        return copy.deepcopy(admitted)
    review, after, delta, reference = None, before, {}, None
    previous = receipts[-1]["sha256"] if receipts else None
    if helper_review is not None:
        after, review = reviewed_identities(run, execution, coordinator, prepared, before, helper_review)
        delta = review["files"]
        reference = {"reference": Path(helper_review).absolute().relative_to(run).as_posix(),
                     "sha256": digest(review)}
    proof = _bounded({**_static(prepared), "previous_adoption_sha256": previous,
                      "identities_before": before, "identities": after,
                      "helper_delta": delta, "helper_review": reference})
    require(admitted is None or proof == admitted, "pending source diagnostic changed")
    return proof


def adopt_pending_source_helpers(run, execution, classification_id, dispatch_id, session):
    """Append one counted helper adoption; never change prepare, basis or worker records."""
    from workflow_objectives import authorize_coordinator
    from workflow_revision import _directory, _read, _save
    from workflow_support_revision import _repair_owner
    run = run.absolute()
    owner = _repair_owner()
    with engine._execution_transition_lock(run, execution), owner._transition_lock(run, execution):
        authorize_coordinator(run, session, owner="agentic-sdlc")
        authority = _authority(run, execution, classification_id, dispatch_id)
        context = authority["pending_source_context"]
        require(context["helper_delta"] and context["helper_review"], "adoption requires reviewed helper changes")
        pending_source_context(run, execution, session,
                               helper_review=run / context["helper_review"]["reference"], admitted=context)
        directory = _directory(run, execution, context["revision_id"], "source")
        prepared = _read(directory / "prepare.json", "workflow/source-revision-prepare-v1")
        _identities, receipts = effective_identities(run, execution, prepared,
                                                    _original_identities(run, execution, prepared))
        saved_authority = {key: value for key, value in authority.items() if key != "pending_source_context"}
        if receipts and receipts[-1]["context"] == context:
            require(receipts[-1]["authority"] == saved_authority, "adoption replay authority changed")
            return receipts[-1]
        require(len(receipts) < 64, "pending helper inventory is full")
        value = {"schema": ADOPTION, "execution_id": execution, "revision_id": prepared["revision_id"],
                 "prepare_sha256": prepared["sha256"], "ordinal": len(receipts) + 1,
                 "previous_sha256": receipts[-1]["sha256"] if receipts else None,
                 "context": context, "authority": saved_authority}
        _bounded({**value, "sha256": digest(value)})
        return _save(_root(run, execution, prepared["revision_id"]) / f"{len(receipts) + 1:04d}.json", value)
