"""Reviewed final-check isolation and durable, bidirectional effect exclusion.

Call mutation/compatibility functions under the existing project lock. This owner
does not acquire runtime-use locks, execute checks, release resources, or turn a
review assertion into an OS sandbox. Missing effect evidence remains exclusive.
"""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import re
import stat
import shutil
import sys

from workflow_state import WorkflowError, read, write, digest, stable

SCHEMA = "workflow/validation-isolation-review-v1"
CLAIM = "workflow/validation-isolation-claim-v1"
SHA = re.compile(r"[0-9a-f]{64}\Z")
MAX_RECORD = 4 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise WorkflowError("VALIDATION_ISOLATION_INVALID", message)


def _available(condition, message):
    if not condition:
        raise WorkflowError("VALIDATION_ISOLATION_BUSY", message)


def _root(run):
    return Path(run) / "validation-isolation"


def _immutable(path, value):
    require(len(stable(value)) <= MAX_RECORD, "isolation evidence exceeds bound")
    if path.exists():
        require(read(path) == value, "immutable isolation evidence changed")
    else:
        write(path, value, exclusive=True)


def _regular_hash(path, *, limit=64 * 1024 * 1024, tool=False):
    path = Path(path)
    require(path.is_absolute() and path == path.resolve(), "isolation evidence path is not physical")
    before = path.lstat()
    # Shared tool binaries under CI caches are commonly root-owned and left
    # permissive by the image (hosted runners chmod -R 777 /opt). Tool
    # identity is bound by digest plus inode/mtime stability below, so only
    # owner-written evidence keeps the strict owner and write-bit gate.
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
            and (before.st_uid in (os.getuid(), 0) if tool
                 else before.st_uid == os.getuid() and not before.st_mode & 0o022)
            and before.st_size <= limit, "unsafe isolation evidence file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        opened = os.fstat(fd)
        require((before.st_dev, before.st_ino) == (opened.st_dev, opened.st_ino), "evidence replaced on open")
        size, result = 0, hashlib.sha256()
        while chunk := os.read(fd, 65536):
            size += len(chunk)
            require(size <= limit, "isolation evidence exceeds bound")
            result.update(chunk)
        after = os.fstat(fd)
        current = path.lstat()
        keys = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
        require(all(getattr(opened, k) == getattr(after, k) == getattr(current, k) for k in keys),
                "isolation evidence changed during read")
        return result.hexdigest()
    finally:
        os.close(fd)


def _commands(checks, cwd):
    result = []
    for check in checks:
        env = {key: os.environ[key] for key in check["environment_keys"] if key in os.environ}
        env.update(PYTHONDONTWRITEBYTECODE="1", GIT_TERMINAL_PROMPT="0")
        argv = [sys.executable if arg == "{python}" else arg for arg in check["argv"]]
        candidate = str(Path(cwd) / argv[0]) if "/" in argv[0] else argv[0]
        search = os.pathsep.join(str(Path(cwd) / entry) for entry in env.get("PATH", os.defpath).split(os.pathsep))
        executable = shutil.which(candidate, path=search)
        physical = str(Path(executable).resolve()) if executable else None
        result.append({"id": check["id"], "argv": argv, "environment_sha256": digest(env),
                       "invocation_path": executable, "executable_path": physical})
    return result


def validation_subject(run, execution, wave=None, task=None, *, target=None, cwd=None, plan=None):
    import workflow_validation as v
    import workflow_execution as e
    if target is None:
        if wave is None:
            import workflow_candidate as candidate
            import workflow_execution as e
            target, cwd = candidate._target_identity(run, execution, e._load_coordinator(run, execution))
        else:
            target, cwd = v.target(run, execution, wave, task)
    plan = plan or v.load_plan(run, execution)
    checks = v.checks_for(plan, stage=v._stage(wave, task), task_id=task)
    expected_branch = (read(e.assignment_path(run, execution, wave, task))["branch"] if task
                       else e._load_coordinator(run, execution)["integration_branch"])
    return {"kind": "final" if wave is None else "validation", "execution_id": execution,
            "cwd": str(cwd), "branch": expected_branch, "target": target, "checks_sha256": digest(checks),
            "plan_sha256": v.digest(plan), "commands": _commands(checks, cwd)}


def acceptance_subject(assignment, policy, target):
    checks = [row["check"] for row in policy["criteria"]
              if row.get("disposition", "check") == "check" and row.get("purpose", "implementation") == "implementation"]
    supported = all(c.get("kind") == "command" and "definition" in c for c in checks)
    return {"kind": "acceptance", "execution_id": assignment["execution_id"],
            "cwd": assignment["worktree"], "branch": assignment.get("branch"), "target": target,
            "checks_sha256": digest(policy), "assignment_digest": assignment["assignment_digest"],
            "supports_isolation": supported,
            "commands": _commands([c["definition"] for c in checks], assignment["worktree"]) if supported else []}


def runtime_subject(assignment, resource):
    from workflow_task_acceptance import snapshot_tree
    return {"kind": "runtime", "execution_id": assignment["execution_id"],
            "cwd": assignment["worktree"], "branch": assignment["branch"], "assignment_digest": assignment["assignment_digest"],
            "basis_sha256": assignment["basis_sha256"], "resource": resource,
            "tree": snapshot_tree(Path(assignment["worktree"]), assignment["base_head"]),
            "domains_sha256": digest(assignment["conflict_domains"])}


def _canonical_subject(run, subject):
    """Never authorize an arbitrary caller's asserted effect identity."""
    import workflow_execution as e
    kind, execution = subject.get("kind"), subject.get("execution_id")
    e._require_id(execution, e.EXECUTION_ID_RE, "execution ID")
    if kind in {"final", "validation"}:
        target = subject.get("target", {})
        return validation_subject(run, execution, target.get("wave_id"), target.get("task_id"))
    from workflow_resources import historical_assignment
    matches = []
    coordinator = e._load_coordinator(run, execution)
    for task, wave in coordinator["task_waves"].items():
        path = e.assignment_path(run, execution, wave, task)
        if path.exists():
            assignment = historical_assignment(path)
            if assignment["assignment_digest"] == subject.get("assignment_digest"):
                matches.append(assignment)
    require(len(matches) == 1, "isolation effect has no exact current assignment")
    assignment = matches[0]
    if kind == "runtime":
        require("runtime:" + str(subject.get("resource")) in assignment["conflict_domains"],
                "runtime effect is outside its assignment")
        return runtime_subject(assignment, subject["resource"])
    require(kind == "acceptance", "unsupported isolation effect kind")
    import workflow_task_acceptance as a
    state = read(e.task_path(run, execution, assignment["wave_id"], assignment["task_id"]))
    policy = a.assignment_policy(assignment)
    tree = a.snapshot_tree(Path(assignment["worktree"]), assignment["base_head"])
    target = {"assignment_digest": assignment["assignment_digest"], "basis_sha256": assignment["basis_sha256"],
              "attempt": state["attempt"], "tree": tree, "policy_sha256": a.digest(policy),
              "key": a._task_key(assignment, state["attempt"]),
              **{k: assignment[k] for k in ("execution_id", "wave_id", "task_id")}}
    return acceptance_subject(assignment, policy, target)


def _validate_review(run, value, *, subject=None):
    require(type(value) is dict and set(value) == {"schema", "subject", "files", "tools", "effects", "review"}
            and value["schema"] == SCHEMA, "invalid isolation review schema")
    observed = value["subject"]
    require(type(observed) is dict and (subject is None or observed == subject), "isolation subject changed")
    cwd = Path(observed["cwd"])
    require(cwd.is_absolute() and cwd == cwd.resolve(), "isolation checkout identity changed")
    import workflow_execution as e
    coordinator = e._load_coordinator(run, observed["execution_id"])
    registered = e.worktrees(Path(coordinator["git_root"]))
    branch = observed.get("branch")
    require(isinstance(branch, str) and branch and cwd in registered
            and registered[cwd].get("branch") == "refs/heads/" + branch
            and e.branch(cwd) == branch and e.git_common_dir(cwd) == Path(coordinator["git_common_dir"]),
            "reviewed checkout branch ownership changed")
    require(observed.get("supports_isolation", True) is True, "this evaluator requires global runtime isolation")
    for command in observed.get("commands", []):
        require(command["executable_path"] in value["tools"], "review omits the actual evaluator executable")
    effects = value["effects"]
    require(type(effects) is dict and set(effects) == {"reads", "writes", "network", "resources", "external", "shared_cache"}
            and effects["reads"] == [str(cwd)] and effects["shared_cache"] is False,
            "complete checkout-local effects are required")
    require(type(effects["writes"]) is list and len(effects["writes"]) <= 16, "bounded private outputs required")
    private = Path(run) / "execution" / observed["execution_id"] / "validation" / "private" / digest(observed)
    for name in effects["writes"]:
        path = Path(name)
        require(path.is_absolute() and path == path.resolve() and path.is_relative_to(private),
                "validation output is not operation-private")
    if observed["kind"] == "runtime":
        require(effects["resources"] == [observed["resource"]]
                and effects["network"] in {"none", "resource-scoped"}
                and effects["external"] == "resource-owner", "runtime scope is incomplete")
    else:
        require(effects["network"] == effects["external"] == "none" and effects["resources"] == [],
                "shared or unknown evaluator runtime effects remain exclusive")
    review = value["review"]
    require(type(review) is dict and set(review) == {"code_review", "security_review", "findings"}
            and review["code_review"] == review["security_review"] == "passed"
            and isinstance(review["findings"], str) and 1 <= len(review["findings"]) <= 8192,
            "reviewed complete effects and findings are required")
    from workflow_security import contains_sensitive
    require(not contains_sensitive(stable(value).decode()), "sensitive isolation evidence is forbidden")
    for field, maximum in (("files", 128), ("tools", 16)):
        mapping = value[field]
        require(type(mapping) is dict and 0 < len(mapping) <= maximum, "bounded source and tool evidence required")
        for name, expected in mapping.items():
            require(type(name) is str and SHA.fullmatch(str(expected)), "invalid isolation evidence digest")
            path = Path(name) if field == "tools" else cwd / name
            if field == "files":
                require(not Path(name).is_absolute() and ".." not in Path(name).parts
                        and path.is_relative_to(cwd), "source evidence escapes checkout")
            require(_regular_hash(path, tool=field == "tools") == expected, "isolation source or executable changed")
    return value


def admit_review(run, execution, value, *, session):
    import workflow_execution as e
    from workflow_objectives import authorize_coordinator
    from workflow_author_operations import guard_mutation
    with e._execution_transition_lock(run, execution):
        authorize_coordinator(run, session)
        guard_mutation(run, "verification", execution)
        require(value.get("subject", {}).get("execution_id") == execution, "foreign isolation execution")
        subject = _canonical_subject(run, value["subject"])
        _validate_review(run, value, subject=subject)
        directory = _root(run) / "reviews" / digest(subject)
        _immutable(directory / "review.json", value)
        _immutable(directory / "selection.json", {"review_sha256": digest(value)})
        return {"subject_sha256": digest(subject), "review_sha256": digest(value)}


def review_for(run, subject):
    directory = _root(run) / "reviews" / digest(subject)
    if not directory.exists() and not directory.is_symlink():
        return None
    selection = read(directory / "selection.json")
    value = read(directory / "review.json")
    require(selection == {"review_sha256": digest(value)}, "isolation review selection changed")
    return _validate_review(run, value, subject=subject)


def _claims(run):
    return sorted(_root(run).glob("claims/*/claim.json"))


def active_claims(run, *, exclude=None):
    """No absent operation, orphan claim, or historical global owner is ignored."""
    from workflow_validation import digest as operation_digest
    rows, scoped = [], set()
    for path in _claims(run):
        claim = read(path)
        require(set(claim) == {"schema", "operation", "target", "subject", "review_sha256"}
                and claim["schema"] == CLAIM and claim["operation"] == operation_digest(claim["target"])
                and path.parent.name == claim["operation"], "invalid isolation claim")
        key = (claim["target"]["execution_id"], claim["operation"])
        require(claim["subject"].get("kind") == "final"
                and claim["subject"].get("target") == claim["target"], "claim subject changed")
        scoped.add(key)
        operation = Path(run) / "execution" / key[0] / "validation/operations" / (key[1] + ".json")
        if operation.exists():
            _bound_claim(read(operation), claim)
        release = path.with_name("release.json")
        if release.exists():
            value = read(release)
            require(operation.exists() and value == {"claim_sha256": digest(claim),
                    "operation_sha256": digest(read(operation))} and _terminal(read(operation)),
                    "isolation claim release lost exact terminal proof")
            continue
        if key == exclude:
            continue  # Caller separately proves its original scope; cleanup may admit an exact helper repair.
        value = review_for(run, claim["subject"])
        require(value is not None and digest(value) == claim["review_sha256"], "claim review changed")
        rows.append({"mode": "checkout-local", "claim": claim, "review": value})
    for path in sorted((Path(run) / "execution").glob("*/validation/operations/*.json")):
        operation = read(path)
        target = operation.get("target", {})
        if target.get("wave_id") is not None or target.get("task_id") is not None or _terminal(operation):
            continue
        key = (path.parents[2].name, path.stem)
        if key == exclude:
            continue
        authorization = operation.get("authorization", {"mode": "global"})
        if authorization.get("mode") == "checkout-local":
            require(key in scoped, "running scoped validation lost its claim")
        elif key not in scoped:
            require(authorization == {"mode": "global"}, "unknown validation authorization")
            rows.append({"mode": "global", "execution_id": key[0], "operation": key[1]})
    return rows


def _terminal(operation):
    return operation.get("status") == "verified" or (
        operation.get("status") == "interrupted" and operation.get("termination_proven") is True)


def _projection(run, execution):
    import workflow_execution as e
    coordinator = e._load_coordinator(run, execution)
    tasks = e.parse_locked_plan(Path(coordinator["plan_path"]).read_text())
    require(bool(tasks) and all(t.ownership_complete for t in tasks), "incomplete validation claim footprint")
    return replace(tasks[0], write_claims=tuple({c for t in tasks for c in t.write_claims}),
                   conflict_domains=tuple(sorted({d for t in tasks for d in t.conflict_domains})))


def _compatible(run, claim, execution, task=None, cwd=None, expected_branch=None):
    import workflow_execution as e
    _available(claim["mode"] == "checkout-local", "global final validation excludes new peer effects")
    subject = claim["claim"]["subject"]
    _available(subject["execution_id"] != execution, "final validation excludes its selected execution")
    proposed = task or _projection(run, execution)
    _available(not e.tasks_conflict(_projection(run, subject["execution_id"]), proposed),
            "peer effect conflicts with validation ownership")
    owner = e._load_coordinator(run, execution)
    peer = Path(cwd or owner["integration_worktree"])
    target = Path(subject["cwd"])
    e._reject_symlink_components(peer, "validation peer checkout")
    _available(peer.resolve() != target and not peer.is_relative_to(target) and not target.is_relative_to(peer),
            "validation and peer checkouts overlap")
    expected_branch = expected_branch or (owner["integration_branch"] if peer == Path(owner["integration_worktree"]) else None)
    registered = e.worktrees(Path(owner["git_root"]))
    target_owner = e._load_coordinator(run, subject["execution_id"])
    target_registered = e.worktrees(Path(target_owner["git_root"]))
    require(isinstance(expected_branch, str) and expected_branch
            and peer in registered and registered[peer].get("branch") == "refs/heads/" + expected_branch
            and e.branch(peer) == expected_branch, "peer checkout branch ownership changed")
    require(target in target_registered and subject["branch"] == target_owner["integration_branch"]
            and target_registered[target].get("branch") == "refs/heads/" + subject["branch"]
            and e.branch(target) == subject["branch"], "candidate checkout branch ownership changed")
    peer_common, target_common = e.git_common_dir(peer), e.git_common_dir(target)
    require(peer_common == Path(owner["git_common_dir"]) and target_common == Path(target_owner["git_common_dir"]),
            "checkout Git ownership changed")
    _available(peer_common != target_common or expected_branch != subject["branch"],
               "peer and final validation share a mutable Git ref")


def require_worker_compatible(run, key, task):
    for claim in active_claims(run):
        _compatible(run, claim, key[0], task)


def require_effect_compatible(run, subject):
    claims = active_claims(run)
    review = review_for(run, subject)
    if claims:
        require(review is not None, "peer operation effects are unknown during final validation")
        for claim in claims:
            _compatible(run, claim, subject["execution_id"], cwd=subject["cwd"], expected_branch=subject.get("branch"))
    return digest(review) if review else None


def _peer_operations(run, execution):
    roots = [(Path(run) / "task-acceptance", "acceptance")]
    roots += [(p, "validation") for p in (Path(run) / "execution").glob("*/validation")]
    for root, kind in roots:
        for path in sorted((root / "operations").glob("*.json")):
            value = read(path)
            if _terminal(value):
                continue
            target = value.get("target", {})
            if target.get("execution_id") == execution:
                if kind == "validation" and target.get("wave_id") is None and target.get("task_id") is None:
                    continue  # This exact final producer is checked by its claim.
                require(False, "selected evaluator remains active")
            binding = value.get("effect_authorization")
            require(type(binding) is dict and set(binding) == {"subject", "review_sha256"},
                    "active peer evaluator has no frozen effect scope")
            require(binding["subject"].get("kind") == kind
                    and binding["subject"].get("target") == target, "active evaluator binding changed")
            require(_canonical_subject(run, binding["subject"]) == binding["subject"],
                    "active evaluator source or environment changed")
            review = review_for(run, binding["subject"])
            require(review is not None and digest(review) == binding["review_sha256"],
                    "active peer evaluator scope changed")
            yield binding["subject"]


def _verify_peers(run, subject, *, operation=None):
    import workflow_execution as e
    from workflow_task_claims import inventory
    from workflow_resources import active_leases, IDENTITY
    execution = subject["execution_id"]
    own = {"mode": "checkout-local", "claim": {"subject": subject}}
    for claim in active_claims(run, exclude=(execution, operation) if operation else None):
        require(False, "another final validator or orphan claim remains active")
    tasks, active, reserved, _ = inventory(run)
    assignments = {}
    for key in active | reserved:
        require(key[0] != execution, "selected candidate has an active or reserved writer")
        _compatible(run, own, key[0], tasks[key])
        path = e.assignment_path(run, *key)
        if path.exists():
            assignment = read(path)
            e._assert_current_assignment(run, key[0], e._load_coordinator(run, key[0]), assignment)
            _compatible(run, own, key[0], tasks[key], assignment["worktree"], assignment["branch"])
            assignments[assignment["assignment_digest"]] = assignment
    for peer in _peer_operations(run, execution):
        _compatible(run, own, peer["execution_id"], cwd=peer["cwd"], expected_branch=peer.get("branch"))
    for lease in active_leases(run):
        assignment = assignments.get(lease.get("assignment_digest"))
        require(assignment is not None and all(lease.get(k) == assignment[k] for k in IDENTITY),
                "active runtime lease is shared, selected or unowned")
        from workflow_resources import _lease
        state = read(e.task_path(run, assignment["execution_id"], assignment["wave_id"], assignment["task_id"]))
        require(state["status"] == "running" and lease == _lease(assignment, state, lease["resource"])
                and "runtime:" + lease["resource"] in assignment["conflict_domains"],
                "runtime native worker or declared resource changed")
        binding = runtime_binding(run, lease)
        require(binding is not None, "active runtime lease has no original effect scope")
        peer = runtime_subject(assignment, lease["resource"])
        require(peer == binding["subject"], "active runtime source or identity changed")
        value = review_for(run, peer)
        require(value is not None and digest(value) == binding["review_sha256"], "runtime review changed")
        _compatible(run, own, peer["execution_id"], cwd=peer["cwd"], expected_branch=peer.get("branch"))


def _bound_claim(record, claim):
    require(record.get("isolation_claim", claim) == claim
            and record.get("target") == claim["target"] and record.get("authorization") == {
        "mode": "checkout-local", "claim_sha256": digest(claim), "review_sha256": claim["review_sha256"]},
        "validation operation lost its exact claim authorization")


def producer_target(run, execution, plan):
    """Canonical final producer only; ordinary candidate reads remain global."""
    import workflow_execution as e
    from workflow_candidate import _target_identity
    coordinator = e._load_coordinator(run, execution)
    e._verify_execution_objective_impact(run, execution, coordinator)
    identity, cwd = _target_identity(run, execution, coordinator)
    candidate_policy(run, identity, cwd, plan)
    return identity, cwd


def verify_operation(run, execution, operation):
    """Before each check/finalization, verify the original reservation and scope."""
    import workflow_validation as v
    value = read(v._root(run, execution) / "operations" / (operation + ".json"))
    identity = value["target"]
    require(v.digest(identity) == operation and identity["execution_id"] == execution,
            "validation operation identity changed")
    plan = v.load_plan(run, execution)
    require(value["plan_sha256"] == v.digest(plan), "validation operation plan changed")
    if identity["wave_id"] is None:
        authorization = value.get("authorization", {"mode": "global"})
        if authorization.get("mode") == "checkout-local":
            claim = read(_root(run) / "claims" / operation / "claim.json")
            _bound_claim(value, claim)
            require(review_for(run, claim["subject"]) is not None, "validation scope disappeared")
        else:
            require(authorization == {"mode": "global"}, "unknown validation authorization")
            # A review admitted later cannot upgrade an already-running global owner.
            from workflow_deferred_writers import require_no_live_writers
            from workflow_resources import require_released
            require_no_live_writers(run)
            require_released(run)
        observed = producer_target(run, execution, plan)[0]
    else:
        observed, cwd = v.target(run, execution, identity["wave_id"], identity["task_id"])
        subject = validation_subject(run, execution, identity["wave_id"], identity["task_id"],
                                     target=observed, cwd=cwd, plan=plan)
        binding = value.get("effect_authorization")
        if binding is None:
            require(not active_claims(run), "unscoped evaluator conflicts with final validation")
        else:
            require(binding == effect_binding(run, subject), "original evaluator scope changed")
    require(observed == identity, "validation operation target changed")


def candidate_policy(run, identity, cwd, plan):
    subject = validation_subject(run, identity["execution_id"], target=identity, cwd=cwd, plan=plan)
    review = review_for(run, subject)
    if review is None:
        from workflow_deferred_writers import require_no_live_writers
        from workflow_resources import require_released
        from workflow_validation import digest as operation_digest
        require(not active_claims(run, exclude=(identity["execution_id"], operation_digest(identity))),
                "another final validation remains active")
        require(not list(_peer_operations(run, identity["execution_id"])), "global final validation excludes active peer evaluators")
        require_no_live_writers(run)
        require_released(run)
    else:
        from workflow_validation import digest as operation_digest
        _verify_peers(run, subject, operation=operation_digest(identity))
    return subject, review


def reserve(run, identity, cwd, plan, *, coordinator_sha):
    """Prepare the original non-executing operation before publishing its claim."""
    require(isinstance(coordinator_sha, str) and SHA.fullmatch(coordinator_sha), "producer authority identity is required")
    subject, review = candidate_policy(run, identity, cwd, plan)
    from workflow_validation import digest as operation_digest, _root as validation_root
    operation = operation_digest(identity)
    claim = None
    authorization = {"mode": "global"}
    if review is not None:
        path = _root(run) / "claims" / operation / "claim.json"
        require(not path.exists(), "prior validation claim requires exact recovery, not replay")
        claim = {"schema": CLAIM, "operation": operation, "target": identity,
                 "subject": subject, "review_sha256": digest(review)}
        authorization = {"mode": "checkout-local", "claim_sha256": digest(claim), "review_sha256": digest(review)}
    intent = {"schema": "workflow/validation-operation-v2", "target": identity,
              "plan_sha256": operation_digest(plan), "status": "preparing",
              "coordinator_session_sha256": coordinator_sha, "authorization": authorization}
    if claim is not None:
        intent["isolation_claim"] = claim
    # No evaluator can start from preparing. Every subsequent publication cut
    # retains an authentic original operation for counted owner reconciliation.
    write(validation_root(run, identity["execution_id"]) / "operations" / (operation + ".json"), intent, exclusive=True)
    if claim is not None:
        _immutable(path, claim)
    return intent


def release(run, execution, operation):
    path = _root(run) / "claims" / operation / "claim.json"
    if not path.exists():
        return
    claim = read(path)
    require(claim["target"]["execution_id"] == execution, "foreign validation release")
    record = read(Path(run) / "execution" / execution / "validation/operations" / (operation + ".json"))
    _bound_claim(record, claim)
    require(_terminal(record), "validation termination is not proven")
    if record.get("status") == "verified":
        require(all(o.get("local_group_quiescent") is True for o in record["receipt"]["outcomes"]),
                "validation child cleanup is not proven")
        from workflow_validation import _root as validation_root, digest as receipt_digest
        root = validation_root(run, execution)
        receipt = record["receipt"]
        fingerprint = receipt_digest(receipt)
        require(read(root / "receipts" / (fingerprint + ".json")) == receipt
                and read(root / "produced" / (fingerprint + ".json")) == {
                    "receipt_sha256": fingerprint, "target_sha256": operation}
                and read(root / "targets" / (operation + ".json")) == {"receipt_sha256": fingerprint},
                "validation publication is incomplete")
    _immutable(path.with_name("release.json"), {"claim_sha256": digest(claim), "operation_sha256": digest(record)})


def recovery_policy(run, identity, original, cwd):
    """Original scoped cleanup only; this never admits another evaluator."""
    authorization = original.get("authorization", {"mode": "global"})
    if authorization == {"mode": "global"}:
        from workflow_deferred_writers import require_no_live_writers
        from workflow_resources import require_released
        require_no_live_writers(run)
        require_released(run)
        return
    from workflow_validation import digest as operation_digest
    operation = operation_digest(identity)
    claim_path = _root(run) / "claims" / operation / "claim.json"
    if claim_path.exists():
        claim = read(claim_path)
    else:
        require(original.get("status") == "preparing", "running validation lost its claim")
        claim = original.get("isolation_claim")
        require(isinstance(claim, dict) and claim.get("operation") == operation
                and claim.get("schema") == CLAIM, "preparing validation lost its original custody intent")
    _bound_claim(original, claim)
    subject = claim["subject"]
    require(subject["target"] == identity and subject["cwd"] == str(cwd), "recovery scope changed")
    directory = _root(run) / "reviews" / digest(subject)
    review = read(directory / "review.json")
    require(digest(review) == claim["review_sha256"]
            and read(directory / "selection.json") == {"review_sha256": digest(review)}
            and review["subject"] == subject, "original recovery review changed")
    # The recovery owner separately proves unchanged candidate bytes and exact
    # approved helper-only drift. Rehashing those intentionally repaired tools
    # here would obstruct proven cleanup, not protect a future workload.
    _verify_peers(run, subject, operation=operation)


def require_quiescent(run, execution=None):
    for claim in active_claims(run):
        owner = claim.get("execution_id") or claim["claim"]["target"]["execution_id"]
        require(execution is not None and owner != execution, "final validation custody is not quiescent")


def effect_binding(run, subject):
    identity = require_effect_compatible(run, subject)
    return {"subject": subject, "review_sha256": identity} if identity else None


def _runtime_path(run, lease):
    return _root(run) / "runtime" / digest({k: v for k, v in lease.items() if k != "status"})


def runtime_binding(run, lease):
    directory = _runtime_path(run, lease)
    if not directory.exists():
        return None
    selected = read(directory / "current.json")
    require(set(selected) == {"nonce"} and re.fullmatch(r"[0-9a-f]{32}", str(selected["nonce"])),
            "runtime scope selector is invalid")
    value = read(directory / (selected["nonce"] + ".json"))
    require(value.get("lease") == lease and set(value) == {"lease", "before_lease", "subject", "review_sha256", "nonce"}
            and value["nonce"] == selected["nonce"],
            "runtime scope publication is incomplete or foreign")
    released = directory / (value["nonce"] + ".released.json")
    if released.exists():
        require(read(released) == {"binding_sha256": digest(value)}, "runtime release binding changed")
        return None
    return value if value["review_sha256"] is not None else None


def runtime_admission(run, assignment, lease, *, existing=False, before_lease=None):
    """Caller holds use/P/resource locks. Never reacquire the resource lock."""
    root = _root(run)
    if not active_claims(run) and not (root / "reviews").exists() and not (root / "runtime").exists():
        return
    subject = runtime_subject(assignment, lease["resource"])
    proof = require_effect_compatible(run, subject)
    directory = _runtime_path(run, lease)
    if existing:
        binding = runtime_binding(run, lease) if directory.exists() else None
        if directory.exists():
            selected = read(directory / "current.json")
            require(not (directory / (selected["nonce"] + ".released.json")).exists(),
                    "interrupted runtime release requires canonical cleanup")
        if active_claims(run):
            require(binding is not None, "active lease cannot be retrospectively scoped")
        if binding is not None:
            require(binding["subject"] == subject and binding["review_sha256"] == proof, "runtime use scope changed")
        return
    if proof is not None or directory.exists():
        import uuid
        nonce = uuid.uuid4().hex
        if (directory / "current.json").exists():
            selected = read(directory / "current.json")
            prior = read(directory / (selected["nonce"] + ".json"))
            if not (directory / (selected["nonce"] + ".released.json")).exists():
                require(prior["before_lease"] == before_lease and prior["lease"] == lease
                        and prior["subject"] == subject and prior["review_sha256"] == proof,
                        "interrupted runtime scope requires exact reconciliation")
                return  # Exact pre-publication continuation; no workload started.
        value = {"lease": lease, "before_lease": before_lease, "subject": subject,
                 "review_sha256": proof, "nonce": nonce}
        _immutable(directory / (nonce + ".json"), value)
        write(directory / "current.json", {"nonce": nonce})


def runtime_released(run, lease):
    directory = _runtime_path(run, lease)
    if directory.exists():
        selected = read(directory / "current.json")
        binding = read(directory / (selected["nonce"] + ".json"))
        require({**binding["lease"], "status": lease["status"]} == lease,
                "runtime cleanup identity changed")
        _immutable(directory / (selected["nonce"] + ".released.json"), {"binding_sha256": digest(binding)})
