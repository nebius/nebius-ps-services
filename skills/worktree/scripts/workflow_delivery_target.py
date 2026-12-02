"""Late-bound destination generations for the existing integration transaction.

Candidate ownership never reserves the human branch. Promotion is performed by
Git's checkout-aware ff-only owner, with a final observation under its lock.
"""
from pathlib import Path
import hashlib

from workflow_state import WorkflowError, digest, lock, read, write


def require(ok, message):
    if not ok:
        raise WorkflowError("DELIVERY_TARGET_INVALID", message)


def _path(primary, name):
    from worktree_state import checked_state_directory, NAME_RE
    require(NAME_RE.fullmatch(name) is not None, "invalid delivery owner name")
    return checked_state_directory(primary) / "delivery-targets" / (name + ".json")


def configure(run_dir, session, candidate):
    """Internal policy declaration; public invocation has no destination flags."""
    from workflow_objectives import authorize_coordinator
    import workflow_projects as projects
    with lock(run_dir / "aggregation/validation-lock"), lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session)
        row = projects.get(run_dir)
        require(candidate == {"mode": "current-checkout", "remote": "origin"},
                "delivery selects the current human checkout with a fresh-default fallback")
        require(run.get("automatic_outer") and row and row["outer"], "delivery requires an owned execution checkout")
        value = {"schema": "workflow/delivery-target-policy-v2", **candidate,
                 "run_id": run_dir.name, "git_common_dir": run["git_common_dir"]}
        path = run_dir / "aggregation/delivery-target-policy.json"
        if path.exists():
            require(read(path) == value, "delivery policy changed; explicit adoption is required")
        else:
            write(path, value, exclusive=True)
        return value


def load(primary, name):
    path = _path(primary, name)
    if not path.exists() and not path.is_symlink():
        return None
    value = read(path)
    require(set(value) == {"schema", "intent", "intent_sha256", "status"}
            and value["schema"] == "workflow/delivery-target-v2"
            and value["status"] in {"planned", "ready", "released"},
            "destination requires explicit quiescent adoption")
    item = value["intent"]
    require(digest(item) == value["intent_sha256"], "destination intent changed")
    run_dir = Path(item["run_dir"])
    require(run_dir.is_absolute()
            and read(run_dir / "aggregation/delivery-targets" / (digest(item) + ".json")) == item,
            "destination has no producer intent")
    import workflow_projects as projects
    from workflow_workspace import load as workspace_input
    row = projects.get(run_dir)
    source = workspace_input(run_dir)
    require(row and item["name"] == name == row["outer"]["name"]
            and row["source_root"] == str(primary) == source["primary"]
            and item["input_sha256"] == digest(source)
            and type(item["generation"]) is int and item["generation"] >= 1
            and item["kind"] in {"human", "owned-default"}, "destination ownership changed")
    if item["kind"] == "human":
        require(item["checkout"] == source["human_checkout"] and item["remote"] is None,
                "human destination differs from registered checkout")
    else:
        suffix = name + "-delivery-" + str(item["generation"])
        require(item["branch"] == "delivery/" + suffix
                and item["checkout"] == str(primary.parent / (primary.name + "-worktrees") / suffix)
                and item["base"] == item["remote"]["default_head"], "owned destination identity changed")
    return value


def _publish(primary, name, intent, status):
    run_dir = Path(intent["run_dir"])
    produced = run_dir / "aggregation/delivery-targets" / (digest(intent) + ".json")
    if produced.exists():
        require(read(produced) == intent, "destination producer changed")
    else:
        write(produced, intent, exclusive=True)
    value = {"schema": "workflow/delivery-target-v2", "intent": intent,
             "intent_sha256": digest(intent), "status": status}
    write(_path(primary, name), value)
    return value


def _identity(primary, value, heads, *, clean=True):
    import worktree_manager as manager
    item = value["intent"]
    path = Path(item["checkout"])
    require(path.exists() and not path.is_symlink() and path.resolve() == path,
            "delivery checkout is missing or unsafe")
    rows = [r for r in manager.list_worktrees(primary) if Path(r.path) == path or r.branch == item["branch"]]
    require(len(rows) == 1 and Path(rows[0].path) == path and rows[0].branch == item["branch"]
            and manager._git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
            == manager._git(primary, "rev-parse", "--path-format=absolute", "--git-common-dir")
            and manager._git(path, "symbolic-ref", "-q", "--short", "HEAD", allowed=(0, 1)) == item["branch"]
            and manager._git(path, "rev-parse", "HEAD") in heads
            and (not clean or not manager.status_paths(path)) and not manager._operation_in_progress(path),
            "delivery checkout/ref changed; retain candidate and reconcile")


def source(primary, manifest):
    value = load(primary, manifest.name)
    if value is None:
        # Explicit manual Worktree integration retains its original contract.
        return {"checkout": str(primary), "branch": manifest.source_branch,
                "ref": manifest.source_ref, "base": manifest.base, "binding": None}
    require(value["status"] in {"ready", "released"}, "destination creation needs recovery")
    item = value["intent"]
    from worktree_interop import load_reservation
    reservation = load_reservation(primary, manifest.name)
    heads = {item["base"]}
    if manifest.status == "integrated":
        heads.add(manifest.integration_head)
    if reservation and reservation.get("state") == "ready":
        heads.add(reservation["integration_head"])
    if recovered_head(primary, manifest.name) is None:
        _identity(primary, value, heads, clean=False)
    return {"checkout": item["checkout"], "branch": item["branch"],
            "ref": "refs/heads/" + item["branch"], "base": item["base"],
            "binding": value["intent_sha256"]}


def _failed_or_uncertain(run_dir, reservation):
    if not reservation:
        return
    for folder in ("operations", "gates"):
        for path in (run_dir / "aggregation" / folder).glob("*.json"):
            previous = read(path)
            if previous.get("target", {}).get("reservation") == reservation["token"]:
                require(previous.get("status", "verified") == "verified" and previous.get("outcome") in {"passed", "destination-moved"},
                        "failed or interrupted acceptance requires its corrective owner")


def ensure(run_dir, row):
    import worktree_manager as manager
    import worktree_interop as interop
    from workflow_workspace import load as workspace_input
    from git_promotion import observe_remote_default, resolve_remote_default
    from workflow_automatic import validate_capability
    from worktree_state import load_manifest
    original = workspace_input(run_dir)
    primary, human, name = Path(original["primary"]), Path(original["human_checkout"]), row["outer"]["name"]
    with interop.integration_transition_lock(primary, name):
        validate_capability(run_dir, primary, name, interop.lifecycle_lease(primary, name))
        value = load(primary, name)
        manifest = load_manifest(primary, name)
        reservation = interop.load_reservation(primary, name)
        # A promotion's uncertain effect is reconciled against its old intent,
        # even if the human has switched branches since the effect occurred.
        if value and (manifest.status == "integrated" or recovered_head(primary, name) is not None):
            return value
        # Finish the exact reserved creation before a new selection can retire
        # it. Cleanup must never inherit a generation with uncreated resources.
        if value and value["status"] == "planned" and value["intent"]["kind"] == "owned-default":
            value = _materialize(primary, name, value)
        require(manager.discover_repository(human)[0] == primary, "human checkout repository changed")
        branch = manager._git(human, "symbolic-ref", "-q", "--short", "HEAD", allowed=(0, 1))
        require(bool(branch), "human checkout has detached HEAD; select a named delivery branch")
        default = observe_remote_default(primary)["default_branch"]
        remote = resolve_remote_default(primary) if branch == default else None
        remote_identity = hashlib.sha256(manager._git(primary, "remote", "get-url", "origin").encode()).hexdigest()
        kind = "owned-default" if remote else "human"
        base = remote["default_head"] if remote else manager._git(human, "rev-parse", "HEAD")
        if value and value["intent"]["kind"] == kind and value["intent"]["base"] == base:
            same = (value["intent"]["remote"] == remote
                    and value["intent"]["human_branch"] == branch
                    and value["intent"]["human_head"] == manager._git(human, "rev-parse", "HEAD")
                    if remote else value["intent"]["branch"] == branch)
            if same and value["intent"]["remote_url_sha256"] == remote_identity:
                return _materialize(primary, name, value)
        _failed_or_uncertain(run_dir, reservation)
        generation = value["intent"]["generation"] + 1 if value else 1
        suffix = name + "-delivery-" + str(generation)
        checkout = manager.checked_worktree_parent(primary) / suffix if remote else human
        selected_branch = "delivery/" + suffix if remote else branch
        if remote:
            require(manager._branch_head(primary, selected_branch) is None and not checkout.exists(),
                    "owned destination collides with existing resources")
        intent = {"run_dir": str(run_dir), "name": name, "input_sha256": digest(original),
                  "generation": generation, "previous": digest(value["intent"]) if value else None,
                  "kind": kind, "branch": selected_branch, "checkout": str(checkout), "base": base,
                  "human_branch": branch, "human_head": manager._git(human, "rev-parse", "HEAD"),
                  "remote": remote, "remote_url_sha256": remote_identity}
        value = _publish(primary, name, intent, "planned")
        return _materialize(primary, name, value)


def _materialize(primary, name, value):
    import worktree_manager as manager
    item = value["intent"]
    if value["status"] == "planned" and item["kind"] == "owned-default":
        path = Path(item["checkout"])
        if not path.exists():
            head = manager._branch_head(primary, item["branch"])
            require(head in {None, item["base"]}, "delivery creation ref drifted")
            args = ["worktree", "add"]
            args += ["--no-track", "-b", item["branch"], str(path), item["base"]] if head is None else [str(path), item["branch"]]
            manager._git(primary, *args)
    _identity(primary, value, {item["base"]}, clean=False)
    return _publish(primary, name, item, "ready") if value["status"] == "planned" else value


def verify_current(primary, name, *, clean=True):
    value = load(primary, name)
    if value is None:
        return
    item = value["intent"]
    _identity(primary, value, {item["base"]}, clean=clean)
    import worktree_manager as manager
    require(hashlib.sha256(manager._git(primary, "remote", "get-url", "origin").encode()).hexdigest()
            == item["remote_url_sha256"], "delivery remote identity changed")
    if item["kind"] == "human":
        from git_promotion import observe_remote_default
        require(observe_remote_default(primary)["default_branch"] != item["branch"],
                "selected human branch became the remote default; reconcile into an owned destination")
    if item["kind"] == "owned-default":
        from git_promotion import verify_remote_default
        from workflow_workspace import load as workspace_input
        human = Path(workspace_input(Path(item["run_dir"]))["human_checkout"])
        require(manager._git(human, "symbolic-ref", "-q", "--short", "HEAD", allowed=(0, 1)) == item["human_branch"]
                and manager._git(human, "rev-parse", "HEAD") == item["human_head"],
                "human destination selection moved; reconcile before promotion")
        require(hashlib.sha256(manager._git(primary, "remote", "get-url", "origin").encode()).hexdigest()
                == item["remote_url_sha256"], "delivery remote identity changed")
        r = item["remote"]
        verify_remote_default(primary, expected_remote=r["remote"], expected_branch=r["default_branch"],
                              expected_ref=r["default_ref"], expected_head=r["default_head"])


def release(run_dir, row):
    value = load(Path(row["source_root"]), row["outer"]["name"])
    if value is None:
        return
    from workflow_automatic import verify_delivery
    verify_delivery(run_dir)
    _publish(Path(row["source_root"]), row["outer"]["name"], value["intent"], "released")


def candidate_only(primary, name):
    """Authenticate automatic candidate ownership before relaxing source guards."""
    value = load(primary, name)
    return value is not None


def checkout(primary, path):
    """Only owned default delivery checkouts are reserved against publication."""
    for p in _path(primary, "probe").parent.glob("*.json"):
        value = load(primary, p.stem)
        for item in generations(primary, p.stem):
            if item["kind"] != "owned-default" or Path(item["checkout"]) != path:
                continue
            if item != value["intent"] or value["status"] != "released":
                return {"status": "owned", "name": p.stem}
            from workflow_automatic import verify_delivery
            proof = verify_delivery(Path(item["run_dir"]))
            import worktree_manager as manager
            tip = manager._branch_head(primary, item["branch"])
            _identity(primary, value, {tip}, clean=False)
            return {"status": "released", "name": p.stem, "branch": item["branch"],
                    "delivered_head": proof["delivered_head"]}

    return None


def recovered_head(primary, name):
    """Observe a journaled promotion without touching a subsequently switched checkout."""
    import worktree_manager as manager
    value = load(primary, name)
    if value is None:
        return None
    item = value["intent"]
    run_dir = Path(item["run_dir"])
    pointer = run_dir / "aggregation/promotion.json"
    if not pointer.exists():
        return None
    intent = read(pointer)
    target = intent["target"]
    require(read(run_dir / "aggregation/promotion-intents" / (digest(intent) + ".json")) == intent,
            "promotion has no immutable producer intent")
    if target.get("destination", {}).get("binding") != value["intent_sha256"]:
        return None
    receipt = read(run_dir / "aggregation/operations" / (digest(target) + ".json"))
    require(digest(receipt) == intent["validation_sha256"] and receipt.get("outcome") == "passed"
            and receipt.get("status") == "verified" and receipt.get("target") == target,
            "promotion validation changed")
    tip = manager._branch_head(primary, item["branch"])
    if tip is None or not manager._is_ancestor(primary, target["head"], tip):
        return None
    require(manager._merge_parents(primary, target["head"]) == (target["source_head"], target["child_head"])
            and manager._git(primary, "rev-parse", target["head"] + "^{tree}") == target["tree"],
            "promoted commit differs from immutable intent")
    return tip


def generations(primary, name):
    value = load(primary, name)
    if value is None:
        return []
    current = value["intent"]
    result = [current]
    root = Path(current["run_dir"]) / "aggregation/delivery-targets"
    while current["previous"]:
        previous = read(root / (current["previous"] + ".json"))
        require(digest(previous) == current["previous"]
                and previous["generation"] == current["generation"] - 1
                and previous["name"] == name and previous["input_sha256"] == current["input_sha256"],
                "destination generation chain changed")
        result.append(previous)
        current = previous
    return result


def cleanup_generations(run_dir, row, *, verify_only=False):
    import worktree_manager as manager
    primary, name = Path(row["source_root"]), row["outer"]["name"]
    for item in generations(primary, name)[1:]:
        if item["kind"] != "owned-default":
            continue
        path = Path(item["checkout"])
        branch = item["branch"]
        proof = run_dir / "aggregation/destination-cleanup" / (digest(item) + ".json")
        intent = {"generation_sha256": digest(item), "head": item["base"]}
        require(not path.is_symlink(), "retired delivery checkout is an unsafe link")
        if verify_only:
            require(proof.exists() and read(proof) == {**intent, "status": "removed"}
                    and not path.exists() and manager._branch_head(primary, branch) is None
                    and not any(Path(r.path) == path for r in manager.list_worktrees(primary)),
                    "prior delivery generation cleanup is unproven")
            continue
        if proof.exists():
            require(read(proof) in ({**intent, "status": "removing"}, {**intent, "status": "removed"}),
                    "destination cleanup intent changed")
        else:
            _identity(primary, {"intent": item}, {item["base"]})
            write(proof, {**intent, "status": "removing"}, exclusive=True)
        if path.exists():
            _identity(primary, {"intent": item}, {item["base"]})
            manager._git(primary, "worktree", "remove", str(path))
        head = manager._branch_head(primary, branch)
        if head is not None:
            require(head == item["base"], "retired delivery branch advanced")
            manager._remove_local_branch(primary, branch, expected_head=head)
        require(not path.exists() and not path.is_symlink()
                and not any(Path(r.path) == path for r in manager.list_worktrees(primary)),
                "retired delivery checkout remains registered")
        write(proof, {**intent, "status": "removed"})
