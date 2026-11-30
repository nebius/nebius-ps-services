"""Journal evidence-only canonical updates across completed factory candidates.

The paired publisher remains the only document writer. This owner neither
changes acceptance nor turns historical validation into proof of the new tree.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

import workflow_execution as engine
import workflow_factory as factory
from workflow_state import digest, lock, read


def require(condition, message):
    if not condition:
        raise engine.ExecutionError("FACTORY_EVIDENCE_INVALID", message)


def _pair(project):
    from project_specs_lib.source_bundle import read_source
    return {key: read_source(project, "docs/" + key + ".md")
            for key in ("requirements", "design")}


def _hashes(pair):
    return {key: hashlib.sha256(value).hexdigest() for key, value in pair.items()}


def evidence_delta(before, after, features):
    """Mask only existing evidence prose, retaining every other byte/marker."""
    require(isinstance(features, list) and 1 <= len(features) <= 64
            and len(set(features)) == len(features)
            and all(isinstance(x, str) and re.fullmatch(r"FEAT-[0-9]{3,}", x) for x in features),
            "select unique existing feature evidence sections")
    require(before["requirements"] == after["requirements"] and before != after,
            "evidence updates must retain requirements and change design evidence")

    def masked(raw):
        require(len(raw) <= 4 * 1024 * 1024, "canonical design exceeds evidence bound")
        text = raw.decode("utf-8")
        spans, found = [], set()
        for feature in features:
            blocks = list(re.finditer(r"(?m)^### " + re.escape(feature) + r":.*$", text))
            require(len(blocks) == 1, "feature heading is absent or ambiguous")
            start = blocks[0].end()
            next_feature = re.search(r"(?m)^### ", text[start:])
            end = start + next_feature.start() if next_feature else len(text)
            block = text[start:end]
            for title in ("Implementation Evidence", "Verification Evidence"):
                headings = list(re.finditer(r"(?m)^#### " + title + r"\r?$", block))
                require(len(headings) == 1, "evidence heading is absent or ambiguous")
                body_start = start + headings[0].end()
                # Comments include the canonical closing marker. Never mask it.
                boundary = re.search(r"(?m)^(?:#{1,6} |[ \t]*<!--)", text[body_start:end])
                body_end = body_start + boundary.start() if boundary else end
                body = text[body_start:body_end]
                require(body.strip() and len(body) <= 65536 and "<!--" not in body
                        and "-->" not in body and "```" not in body and "~~~" not in body,
                        "evidence must be bounded prose without structural directives")
                spans.append((body_start, body_end))
                found.add((feature, title))
        result = text
        for start, end in sorted(spans, reverse=True):
            result = result[:start] + "\n<EVIDENCE>\n" + result[end:]
        return result.encode("utf-8"), found

    require(masked(before["design"]) == masked(after["design"]),
            "canonical update changes content outside the selected evidence prose")


def _references(run, candidate):
    from workflow_unresolved_recovery import _evidence
    require(isinstance(candidate, dict) and set(candidate) == {"features", "pair", "review"}
            and isinstance(candidate["pair"], dict)
            and set(candidate["pair"]) == {"requirements", "design"}, "invalid evidence candidate")
    _evidence(run, [*candidate["pair"].values(), candidate["review"]])
    from project_specs_lib.source_bundle import read_source
    pair = {key: read_source(run, ref["path"]) for key, ref in candidate["pair"].items()}
    require(_hashes(pair) == {key: ref["sha256"] for key, ref in candidate["pair"].items()},
            "candidate bytes changed while reading")
    return pair


def _cohort(run):
    return {path.parent.name: read(path) for path in sorted((run / "execution").glob("*/coordinator.json"))
            if read(path).get("status") not in {"done", "deferred"}}


def _stable_coordinator(value):
    return {key: item for key, item in value.items()
            if key not in {"updated_at", "integration_head", "factory_epoch"}}


def _inventory(run, execution, coordinator):
    """Freeze prior producers, repairs, recovery and plans without rewriting them."""
    roots = [run / "execution" / execution, run / "repairs" / execution,
             run / "unresolved-queue/recovery" / execution, run / "bases" / execution]
    paths = {p for root in roots for p in root.rglob("*") if p.is_file()}
    paths.discard(engine.coordinator_path(run, execution))
    plan = Path(coordinator["plan_path"])
    paths.update(plan.parent.glob(plan.name + "*"))
    pointer = run / "objective-impact/execution" / (execution + ".json")
    if pointer.exists():
        paths.add(pointer)
    require(len(paths) <= 10000, "candidate proof inventory exceeds bound")
    result = {}
    from project_specs_lib.source_bundle import read_source
    for path in sorted(paths):
        require(path.is_relative_to(run), "candidate proof is outside its run")
        name = path.relative_to(run).as_posix()
        result[name] = hashlib.sha256(read_source(run, name)).hexdigest()
    return result


def _ready(run, execution, coordinator):
    from workflow_candidate import _quiescent, _repair_binding
    from workflow_unresolved_recovery import current
    from workflow_validation import verify_recorded_wave
    _quiescent(run, execution, coordinator)
    require(not coordinator.get("factory_finalization"), "candidate is already finalized")
    require(not coordinator.get("authoring_checkpoints"),
            "prior candidate authoring checkpoints require their existing lineage owner")
    recovery = current(run, execution)
    require(recovery is None or recovery["state"] == "resolved", "candidate recovery remains unresolved")
    repair = _repair_binding(run, execution)
    control = run / "repairs" / execution / "repair-control.json"
    require(not control.exists() or not read(control).get("suspended_repairs"),
            "suspended repairs must complete before evidence publication")
    for wave in coordinator["wave_ids"]:
        value = read(engine.wave_path(run, execution, wave))
        if value["status"] == "done":
            verify_recorded_wave(run, execution, value, coordinator)
    return repair


def _directory(run, identity):
    require(isinstance(identity, str) and factory.SHA.fullmatch(identity), "invalid evidence transaction")
    return run / "factory/evidence-updates" / identity


def _check(run, intent, *, replay=False):
    """Revalidate all frozen authority before each effect, including partial replay."""
    factory._quiescent(run)
    cohort = _cohort(run)
    require(set(cohort) == set(intent["cohort"]), "evidence cohort membership changed")
    for execution, frozen in intent["cohort"].items():
        coordinator = cohort[execution]
        require(_stable_coordinator(coordinator) == _stable_coordinator(frozen["coordinator"])
                and _ready(run, execution, coordinator) == frozen["repair"]
                and _inventory(run, execution, coordinator) == frozen["inventory"],
                "candidate authority or historical evidence changed")
        candidate = Path(coordinator["integration_worktree"])
        from workflow_source_revision import _index_flags
        _index_flags(candidate)
        require(engine.clean(candidate) and engine.branch(candidate) == coordinator["integration_branch"],
                "candidate checkout changed")
        journal_path = _directory(run, intent["transaction"]) / (execution + ".json")
        if not replay or not journal_path.exists():
            require(engine.head(candidate) == coordinator["integration_head"]
                    == frozen["coordinator"]["integration_head"]
                    and factory.binding(run, execution, current=False) == frozen["binding"]
                    and coordinator["factory_epoch"] == frozen["binding"],
                    "candidate parent or binding changed")
            continue
        journal = read(journal_path)
        parent, current = frozen["coordinator"]["integration_head"], engine.head(candidate)
        aggregate = engine.head(Path(intent["aggregate"]))
        require(journal.get("schema") == "workflow/candidate-evidence-transition-v1"
                and journal.get("transaction") == intent["transaction"]
                and journal.get("execution_id") == execution and journal.get("before") == frozen["binding"]
                and journal.get("candidate_parent") == parent and journal.get("aggregate_head") == aggregate
                and journal.get("epoch_sha256") == digest(factory.epoch(run)),
                "candidate adoption journal changed")
        selected = factory.binding(run, execution, current=False)
        if current == parent:
            require(coordinator["integration_head"] == parent and selected == frozen["binding"]
                    and coordinator["factory_epoch"] == frozen["binding"], "unmerged candidate binding changed")
            continue
        require(engine.git(candidate, ["show", "-s", "--format=%P", current], "verify replay parents").split() == [parent, aggregate]
                and engine.git(candidate, ["rev-parse", current + "^{tree}"], "verify replay tree") == journal["tree"]
                and _hashes(_pair(candidate / intent["scope"])) == intent["after"],
                "candidate HEAD drifted outside its adoption journal")
        transition = {**journal, "candidate_head": current}
        old = frozen["binding"]
        new = {"schema": "workflow/epoch-binding-v2", "execution_id": execution,
               "epoch_sha256": journal["epoch_sha256"], "generation": old["generation"] + 1,
               "parent": digest(old), "transition": digest(transition)}
        require(selected in (old, new)
                and ((coordinator["integration_head"] == parent and coordinator["factory_epoch"] == old)
                     or (coordinator["integration_head"] == current and coordinator["factory_epoch"] == new and selected == new)),
                "candidate adoption binding or coordinator drifted")


def prepare(run, candidate, *, expected_epoch, session):
    from workflow_objectives import authorize_coordinator
    from workflow_source_revision import _index_flags
    with lock(run.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "source")
        registered, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        identity = digest({"epoch": expected_epoch, "candidate": candidate})
        directory = _directory(run, identity)
        intent_path = directory / "intent.json"
        after = _references(run, candidate)
        if intent_path.exists():
            intent = read(intent_path)
            require(intent["candidate"] == candidate and intent["epoch_sha256"] == expected_epoch,
                    "evidence preparation replay changed")
            # Preparation is read-only once queued; adoption reconciles partial effects.
            require(intent["objective_sha256"] == objective["revisions"][-1]["sha256"],
                    "evidence objective changed")
        else:
            epoch = factory.admission(run)
            require(digest(epoch) == expected_epoch, "evidence epoch changed")
            cohort = _cohort(run)
            require(cohort, "evidence adoption requires completed active candidates")
            first = next(iter(cohort.values()))
            repo, project = Path(first["project_root"]), Path(registered["project_root"])
            require(project == repo / first["project_scope"] and engine.clean(repo)
                    and engine.branch(repo) == first["base_branch"], "aggregate checkout changed")
            _index_flags(repo)
            before = _pair(project)
            evidence_delta(before, after, candidate["features"])
            require(_hashes(before) == epoch["inputs"]["pair"], "canonical pair differs from epoch")
            frozen = {}
            for execution, coordinator in cohort.items():
                repair = _ready(run, execution, coordinator)
                require(coordinator["project_root"] == str(repo)
                        and coordinator["selected_project_root"] == str(project)
                        and coordinator["project_scope"] == first["project_scope"]
                        and engine.head(Path(coordinator["integration_worktree"])) == coordinator["integration_head"]
                        and engine._is_ancestor(repo, engine.head(repo), coordinator["integration_head"])
                        and engine.clean(Path(coordinator["integration_worktree"]))
                        and _pair(Path(coordinator["integration_worktree"]) / coordinator["project_scope"]) == before,
                        "candidate canonical baseline or checkout differs")
                frozen[execution] = {"coordinator": coordinator, "repair": repair,
                                     "binding": factory.binding(run, execution),
                                     "inventory": _inventory(run, execution, coordinator)}
            intent = {"schema": "workflow/factory-evidence-intent-v1", "transaction": identity,
                      "candidate": candidate, "epoch_sha256": expected_epoch,
                      "objective_sha256": objective["revisions"][-1]["sha256"],
                      "aggregate": str(repo), "project": str(project), "scope": first["project_scope"],
                      "branch": engine.branch(repo), "parent": engine.head(repo),
                      "before": _hashes(before), "after": _hashes(after), "cohort": frozen}
            _check(run, intent)
            factory.immutable(intent_path, intent)
        proposal = {"schema": "workflow/factory-evidence-proposal-v1", "transaction": identity,
                    "intent_sha256": digest(intent)}
        reference = "context/factory-evidence-" + identity + ".json"
        factory.immutable(run / reference, proposal)
        queued = factory.queue_change(run, {"reference": reference, "sha256": digest(proposal),
                                     "reason": "Reconcile completed candidate evidence without changing acceptance"},
                                     expected_epoch=expected_epoch, session=session)
        factory.immutable(directory / "queue.json", queued)
        return {"transaction": identity, "intent_sha256": digest(intent),
                "aggregate": intent["aggregate"], "project": intent["project"],
                "expected_git_head": intent["parent"], "before": intent["before"],
                "objective_sha256": intent["objective_sha256"], "basis_sha256": None}


def _commit(run, directory, intent, publication, message):
    from workflow_revision import _changed_paths, _git, _raw_git
    from workflow_source_revision import _index_flags
    from workflow_interop import load, validate_contract_lease, record_promotion
    repo, project = Path(intent["aggregate"]), Path(intent["project"])
    require(engine.branch(repo) == intent["branch"] and _hashes(_pair(project)) == intent["after"],
            "published aggregate bytes or branch changed")
    _index_flags(repo)
    paths = {(Path(intent["scope"]) / "docs" / (key + ".md")).as_posix() for key in intent["after"]}
    base = {"schema": "workflow/factory-evidence-commit-v1", "transaction": intent["transaction"],
            "parent": intent["parent"], "publication_sha256": digest(publication), "message": message}
    path = directory / "commit.json"
    current = engine.head(repo)
    if current == intent["parent"]:
        lease = load(run)
        if lease is not None and lease["mode"] == "managed":
            engine._interop("factory evidence ownership", validate_contract_lease, run, project, current)
        require(_changed_paths(repo, current) <= paths, "aggregate contains unrelated changes")
        _git(repo, "add", "-A")
        staged = set(filter(None, _raw_git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z").decode().split("\0")))
        require(staged and staged <= paths, "evidence index includes unrelated changes")
        for key, sha in intent["after"].items():
            name = (Path(intent["scope"]) / "docs" / (key + ".md")).as_posix()
            require(hashlib.sha256(_raw_git(repo, "show", ":" + name)).hexdigest() == sha,
                    "staged evidence differs from publication")
            mode = _raw_git(repo, "ls-tree", intent["parent"], "--", name).decode().split()[0]
            require(mode in {"100644", "100755"}
                    and _raw_git(repo, "ls-files", "--stage", "--", name).decode().split()[0] == mode,
                    "evidence publication changed canonical file modes")
        journal = {**base, "tree": _git(repo, "write-tree")}
        factory.immutable(path, journal)
        _git(repo, "commit", "-m", message)
        current = engine.head(repo)
    else:
        journal = read(path)
    require(all(journal.get(key) == value for key, value in base.items()) and engine.clean(repo)
            and _git(repo, "rev-list", "--parents", "-n", "1", current).split() == [current, intent["parent"]]
            and _git(repo, "rev-parse", current + "^{tree}") == journal["tree"],
            "aggregate evidence commit differs from its journal")
    engine._require_seal_message(repo, current, message)
    engine._interop("factory evidence promotion", record_promotion, run, project, current)
    return current


def adopt(run, identity, operation_id, message, *, session):
    from workflow_objectives import authorize_coordinator
    from project_specs_lib.transaction import read_spec_publication
    from workflow_revision import _raw_git
    with lock(run.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "source")
        _, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        directory = _directory(run, identity)
        intent = read(directory / "intent.json")
        require(intent["transaction"] == identity
                and digest({"epoch": intent["epoch_sha256"], "candidate": intent["candidate"]}) == identity
                and intent["objective_sha256"] == objective["revisions"][-1]["sha256"],
                "evidence transaction or objective changed")
        engine._reject_sensitive_evidence(message)
        require(isinstance(message, str) and 0 < len(message) <= 256 and "\n" not in message
                and "\r" not in message, "evidence commit requires a bounded subject")
        after = _references(run, intent["candidate"])
        repo = Path(intent["aggregate"])
        before = {key: _raw_git(repo, "show", intent["parent"] + ":" +
                               (Path(intent["scope"]) / "docs" / (key + ".md")).as_posix())
                  for key in intent["before"]}
        evidence_delta(before, after, intent["candidate"]["features"])
        require(_hashes(before) == intent["before"] and _hashes(after) == intent["after"],
                "frozen canonical pair changed")
        publication = read_spec_publication(Path(intent["project"]), operation_id)
        require(publication["git_head"] == intent["parent"] and publication["before"] == intent["before"]
                and publication["after"] == intent["after"]
                and publication["workflow_identity"] == {"objective_sha256": intent["objective_sha256"], "basis_sha256": None},
                "paired publication does not match evidence authority")
        queued = read(directory / "queue.json")
        proposal = {"schema": "workflow/factory-evidence-proposal-v1", "transaction": identity,
                    "intent_sha256": digest(intent)}
        require(read(run / "factory/changes" / (digest(queued) + ".json")) == queued
                and queued["before"] == intent["epoch_sha256"]
                and queued["proposal"]["reference"] == "context/factory-evidence-" + identity + ".json"
                and queued["proposal"]["sha256"] == digest(proposal)
                and read(run / queued["proposal"]["reference"]) == proposal
                and factory.pending(run) in (None, queued), "evidence queue changed")
        _check(run, intent, replay=True)
        aggregate = _commit(run, directory, intent, publication, message)
        epoch = factory.advance(run, expected_epoch=intent["epoch_sha256"], session=session)
        require(epoch["change"] == digest(queued) and epoch["inputs"]["pair"] == intent["after"],
                "evidence epoch changed")
        adopted = {}
        for execution, frozen in intent["cohort"].items():
            _check(run, intent, replay=True)
            coordinator = engine._load_coordinator(run, execution)
            candidate = Path(coordinator["integration_worktree"])
            parent = frozen["coordinator"]["integration_head"]
            path = directory / (execution + ".json")
            base = {"schema": "workflow/candidate-evidence-transition-v1", "transaction": identity,
                    "execution_id": execution, "before": frozen["binding"], "epoch_sha256": digest(epoch),
                    "candidate_parent": parent, "aggregate_head": aggregate}
            if path.exists():
                journal = read(path)
                require(all(journal.get(key) == value for key, value in base.items()), "candidate adoption replay changed")
            else:
                require(engine.head(candidate) == parent and coordinator["integration_head"] == parent
                        and factory.binding(run, execution, current=False) == frozen["binding"],
                        "candidate moved before its adoption journal")
                tree = engine.git(repo, ["merge-tree", "--write-tree", parent, aggregate],
                                  "compute evidence merge tree").splitlines()[0]
                journal = {**base, "tree": tree}
                factory.immutable(path, journal)
            if engine.head(candidate) == parent:
                engine.git(candidate, ["merge", "--no-ff", "--no-edit", aggregate], "adopt canonical evidence epoch")
            current = engine.head(candidate)
            require(engine.clean(candidate)
                    and engine.git(candidate, ["show", "-s", "--format=%P", current], "verify evidence parents").split() == [parent, aggregate]
                    and engine.git(candidate, ["rev-parse", current + "^{tree}"], "verify evidence tree") == journal["tree"]
                    and _hashes(_pair(candidate / intent["scope"])) == intent["after"],
                    "candidate evidence merge differs from its journal")
            changed = set(engine.git(candidate, ["diff", "--name-only", "--no-renames", parent, current],
                                     "verify evidence paths").splitlines())
            allowed = {(Path(intent["scope"]) / "docs" / (key + ".md")).as_posix() for key in intent["after"]}
            require(changed <= allowed and coordinator["integration_head"] in (parent, current),
                    "evidence adoption changed unrelated candidate paths")
            transition = {**journal, "candidate_head": current}
            binding = factory.advance_binding(run, execution, transition)
            require(coordinator["factory_epoch"] in (frozen["binding"], binding), "candidate coordinator binding changed")
            coordinator.update(integration_head=current, factory_epoch=binding)
            engine._save_coordinator(run, execution, coordinator)
            adopted[execution] = transition
        _check(run, intent, replay=True)
        sealed = {"schema": "workflow/factory-evidence-update-v1", "transaction": identity,
                  "intent_sha256": digest(intent), "publication_sha256": digest(publication),
                  "aggregate_head": aggregate, "epoch_sha256": digest(epoch), "candidates": adopted,
                  "requires_fresh_settlement_and_validation": True}
        factory.immutable(directory / "sealed.json", sealed)
        return sealed
