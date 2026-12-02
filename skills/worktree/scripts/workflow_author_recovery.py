"""Historical author closure by a qualified successor; never body execution."""
from pathlib import Path
from dataclasses import replace
import base64
import hashlib

import workflow_author_operations as author
import workflow_hq as hq
from workflow_state import digest, read


def verify_inspection(run, intent, prefix):
    reference = prefix.get("recovery")
    author.require(isinstance(reference, str) and hq.objectives.SHA.fullmatch(reference),
                   "recovery inspection has no immutable authority")
    proof = read(run / "continuation/author" / (reference + ".json"))
    author.require(digest(proof) == reference and proof["intent_sha256"] == digest(intent)
                   and proof["observer_session"] == prefix["session"], "recovery inspection authority changed")
    expected = {**intent["inputs"]["run"], "coordinator_session_sha256": hq.objectives.session_hash(prefix["session"])}
    author.require(hq.role_ancestry(run, intent["inputs"]["run"], expected) == proof["claims"],
                   "historical producer and successor ancestry differ")
    hq.verifier(run, proof["verifier_sha256"])
    from workflow_runtime import contents
    author.require(hashlib.sha256(contents(run / proof["producer"]["path"])).hexdigest()
                   == proof["producer"]["sha256"] == intent["invocation"]["source_sha256"],
                   "historical producer proof changed")
    return proof


def _historical_candidate(run, intent, body, batch):
    """Verify product authority independently from changed verifier code.

    This authenticates a historical result. It grants no current plan, helper,
    factory or worker admission and cannot make a stale basis executable.
    """
    import workflow_execution as engine
    from workflow_recovery_drain import recovery_inventory
    from workflow_tdd_authoring import claims
    from workflow_impact import _basis_path
    old = intent["inputs"]
    coordinator = read(engine.coordinator_path(run, intent["execution_id"]))
    author.require(coordinator == old["coordinator"]
                   and read(run / "objective.json") == old["objective"]
                   and read(_basis_path(run, intent["execution_id"])) == old["basis_pointer"],
                   "historical product authority changed")
    plan = Path(coordinator["plan_path"])
    author.require(plan.parent == run / "plans" and not plan.is_symlink()
                   and hashlib.sha256(plan.read_bytes()).hexdigest() == intent["plan_sha256"],
                   "historical locked plan changed")
    # Instruction changes remain product authority changes; helper changes are
    # separately sealed in the recovery verifier, never relabeled as producer.
    for name, fingerprint in old["helpers"].items():
        path = Path(name)
        if path.name in {"AGENTS.md", "AGENTS.override.md"}:
            author.require(path.is_absolute() and not path.is_symlink()
                           and hashlib.sha256(path.read_bytes()).hexdigest() == fingerprint,
                           "product instructions changed before historical closure")
    checkout = Path(coordinator["integration_worktree"])
    author.require(checkout == checkout.resolve()
                   and checkout in engine.worktrees(Path(old["run"]["git_root"]))
                   and engine.branch(checkout) == coordinator["integration_branch"]
                   and engine.git_common_dir(checkout) == Path(coordinator["git_common_dir"]),
                   "historical candidate registration changed")
    owned = claims(plan.read_text(), coordinator["project_scope"])
    exact = author._subject_claims(author._data_subject(run, intent["execution_id"], batch),
                                   run, intent["execution_id"], owned)
    task = replace(engine.parse_locked_plan(plan.read_text())[0], write_claims=exact,
                   conflict_domains=(), ownership_complete=True)
    writers, active, reserved, _ = recovery_inventory(run)
    author.require(not any(key[0] == intent["execution_id"] for key in active | reserved)
                   and not any(engine.tasks_conflict(task, peer) for peer in writers.values()),
                   "an existing writer overlaps historical candidate custody")
    candidate = author._candidate(checkout, old["observation"]["write_claims"], batch["paths"])
    author.require(candidate == body["candidate"], "historical author candidate changed")


def close(run, operation, native_reference, producer, *, session, generation, failed=False):
    intent = read(author._root(run) / author._identity(operation) / "intent.json")
    author.require(intent.get("schema") == author.SCHEMA and intent.get("run_dir") == str(run)
                   and intent.get("operation_id") == operation, "foreign historical author")
    with author._locks(run, intent["execution_id"], operation):
        hq.authorize_recovery(run, session, generation, "author-close")
        verifier = hq.require_current_verifier(run)
        directory = author._root(run) / operation
        state = read(directory / "state.json")
        if state.get("status") == "closed":
            return author.verify_closed(run, intent["execution_id"], operation)
        allowed = {"prepared", "running", "interrupted", "body_finished"} if failed else {"body_finished"}
        author.require(author.selection(run) == (intent, state) and state["status"] in allowed,
                       "historical recovery requires original selected custody")
        current_run = read(run / "run.json")
        proof = {"schema": "workflow/author-recovery-v1", "intent_sha256": digest(intent),
                 "observer_session": session, "generation": generation,
                 "claims": hq.role_ancestry(run, intent["inputs"]["run"], current_run),
                 "verifier_sha256": verifier, "producer": hq.producer_source(run, intent, producer)}
        from workflow_runtime import immutable
        key = digest(proof)
        immutable(run / "continuation/author" / (key + ".json"), proof)
        with author._closure_inspection(run, intent, session, recovery=key) as inspection:
            batch = author._batch(run, intent["batch_path"], intent["batch_sha256"])
            result = read(directory / "result.json")
            native = author._native(run, intent, result, native_reference)
            author.require((native["exit_code"] != 0) == failed,
                           "terminal disposition differs from the selected recovery action")
            effects = {}
            if failed:
                author.require(result.get("status") in {"failed", "body_finished"}, "original failed result is required")
                before = intent["inputs"]["candidate"]
                checkout = Path(intent["inputs"]["coordinator"]["integration_worktree"])
                after = author._candidate(checkout, intent["inputs"]["observation"]["write_claims"], batch["paths"])
                author._preserved_candidate(before, after, batch)
                for name, replacement in batch["changes"].items():
                    expected = {"sha256": replacement["sha256"], "mode": replacement["mode"],
                                "bytes": len(base64.b64decode(replacement["base64"]))}
                    observed = after["targets"][name]
                    author.require(observed in (before["targets"][name], expected),
                                   "failed candidate differs from original or exact replacement")
                    effects[name] = "published" if observed == expected else "unchanged"
                body = {"schema": "workflow/author-body-v1", "operation_id": operation, "nonce": intent["nonce"],
                        "outcome": "failed", "candidate": after, "children": author._children(run, operation),
                        "provenance": "failed_original_invocation", "effects": effects}
                if (directory / "body.json").exists():
                    body = read(directory / "body.json")
                    author.require(body["candidate"] == after, "original failed body candidate changed")
            else:
                body = read(directory / "body.json")
            author.require((failed or result.get("body_sha256") == digest(body))
                           and body.get("operation_id") == operation and body.get("nonce") == intent["nonce"]
                           and body["children"] == author._children(run, operation),
                           "original body or child proof changed")
            _historical_candidate(run, intent, body, batch)
            if failed and not (directory / "body.json").exists():
                immutable(directory / "body.json", body)
            hq.authorize_recovery(run, session, generation, "author-close")
            receipt = {"schema": "workflow/initial-tdd-author-closed-v1", "operation_id": operation,
                       "execution_id": intent["execution_id"], "intent_sha256": digest(intent),
                       "body_sha256": digest(body), "result_sha256": digest(result),
                       "native_reference": native_reference, "native": native,
                       "close_preflight": author._finish_inspection(inspection),
                       "children": body["children"], "body_outcome": body["outcome"],
                       "candidate_sha256": digest(body["candidate"]), "provenance": body["provenance"]}
            if failed:
                receipt.update(failed_terminal=True, retained_effects=effects)
            return author._publish_closure(run, intent, receipt)
