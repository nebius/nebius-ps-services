"""Automatic final-destination ownership; creation provenance stays immutable.

The existing Worktree integration transaction still owns every merge/promotion.
This module selects its source checkout and releases that checkout only after
the automatic owner's complete delivery proof. It never publishes remotely.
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
    """Admit policy only. No fetch, branch creation or human checkout effects."""
    from workflow_objectives import authorize_coordinator
    import workflow_projects as projects
    with lock(run_dir / "aggregation/validation-lock"), lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session)
        row = projects.get(run_dir)
        require(candidate == {"mode": "fresh-default", "remote": "origin"},
                "delivery policy must select fresh-default from origin")
        require(run.get("automatic_outer") and row and row["outer"]
                and row["state"] in {"allocated", "aggregation-ready"},
                "delivery policy requires an unfinished automatic outer")
        value = {"schema": "workflow/delivery-target-policy-v1", **candidate,
                 "run_id": run_dir.name, "git_common_dir": run["git_common_dir"],
                 "outer": row["outer"], "source_root": row["source_root"]}
        path = run_dir / "aggregation/delivery-target-policy.json"
        if path.exists():
            require(read(path) == value, "delivery policy is immutable")
            return value
        from worktree_interop import load_reservation, load_preparation
        primary, name = Path(row["source_root"]), row["outer"]["name"]
        require(load_reservation(primary, name) is None
                and load_preparation(primary, name) is None
                and not (run_dir / "aggregation/candidate.json").exists(),
                "select a destination before the first aggregate attempt")
        write(path, value, exclusive=True)
        return value


def load(primary, name):
    """Read a produced destination, including after original outer removal."""
    path = _path(primary, name)
    if not path.exists() and not path.is_symlink():
        return None
    value = read(path)
    require(set(value) == {"schema", "intent", "intent_sha256", "status"}
            and value["schema"] == "workflow/delivery-target-v1"
            and value["status"] in {"planned", "refreshing", "ready", "released"},
            "invalid delivery destination record")
    intent = value["intent"]
    require(digest(intent) == value["intent_sha256"], "destination intent changed")
    run_dir = Path(intent["run_dir"])
    require(run_dir.is_absolute(), "destination run path is invalid")
    require(read(run_dir / "aggregation/delivery-targets" / (digest(intent) + ".json")) == intent,
            "destination has no producer intent")
    policy = read(run_dir / "aggregation/delivery-target-policy.json")
    import workflow_projects as projects
    row = projects.get(run_dir)
    require(row and policy["outer"] == row["outer"]
            and policy["run_id"] == row["run_id"] == run_dir.name
            and policy["source_root"] == row["source_root"] == str(primary)
            and policy["git_common_dir"] == row["git_common_dir"]
            and digest(policy) == intent["policy_sha256"]
            and intent["name"] == name == row["outer"]["name"]
            and intent["branch"] == "delivery/" + name
            and intent["checkout"] == str(primary.parent / (primary.name + "-worktrees") / (name + "-delivery")),
            "destination ownership differs from original run")
    require(intent["remote"]["remote"] == policy["remote"] == "origin"
            and isinstance(intent["generation"], int) and intent["generation"] >= 1,
            "destination remote or generation changed")
    return value


def source(primary, manifest):
    value = load(primary, manifest.name)
    if value is None:
        return {"checkout": str(primary), "branch": manifest.source_branch,
                "ref": manifest.source_ref, "base": manifest.base, "binding": None}
    require(value["status"] in {"ready", "released"}, "destination creation needs recovery")
    item = value["intent"]
    from worktree_interop import load_reservation
    reservation = load_reservation(primary, manifest.name)
    heads = {item["remote"]["default_head"]}
    if manifest.status == "integrated":
        heads.add(manifest.integration_head)
    if reservation and reservation.get("state") == "ready":
        heads.add(reservation["integration_head"])
    _identity(primary, value, heads)
    return {"checkout": item["checkout"], "branch": item["branch"],
            "ref": "refs/heads/" + item["branch"], "base": item["remote"]["default_head"],
            "binding": value["intent_sha256"]}


def _publish(primary, name, intent, status):
    run_dir = Path(intent["run_dir"])
    produced = run_dir / "aggregation/delivery-targets" / (digest(intent) + ".json")
    if produced.exists():
        require(read(produced) == intent, "destination producer changed")
    else:
        write(produced, intent, exclusive=True)
    value = {"schema": "workflow/delivery-target-v1", "intent": intent,
             "intent_sha256": digest(intent), "status": status}
    write(_path(primary, name), value)
    return value


def _identity(primary, value, heads, *, clean=True):
    import worktree_manager as manager
    item = value["intent"]
    path = Path(item["checkout"])
    require(path.exists() and not path.is_symlink() and path.resolve() == path,
            "delivery checkout is missing or unsafe")
    rows = [r for r in manager.list_worktrees(primary)
            if Path(r.path) == path or r.branch == item["branch"]]
    require(len(rows) == 1 and Path(rows[0].path) == path and rows[0].branch == item["branch"]
            and manager._git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
            == manager._git(primary, "rev-parse", "--path-format=absolute", "--git-common-dir")
            and manager._git(path, "symbolic-ref", "--short", "HEAD") == item["branch"]
            and manager._git(path, "rev-parse", "HEAD") in heads
            and (not clean or not manager.status_paths(path)) and not manager._operation_in_progress(path),
            "delivery checkout/ref changed")


def ensure(run_dir, row):
    """Materialize or refresh only an aggregation-ready, owner-bound target."""
    policy_path = run_dir / "aggregation/delivery-target-policy.json"
    if not policy_path.exists():
        return None
    import worktree_manager as manager
    import worktree_interop as interop
    from git_promotion import resolve_remote_default, promote_ff_only
    from workflow_automatic import validate_capability
    from worktree_state import load_manifest
    primary, name = Path(row["source_root"]), row["outer"]["name"]
    with interop.integration_transition_lock(primary, name):
        validate_capability(run_dir, primary, name, interop.lifecycle_lease(primary, name))
        policy = read(policy_path)
        value = load(primary, name)
        manifest = load_manifest(primary, name)
        reservation = interop.load_reservation(primary, name)
        if value is not None and value["status"] == "ready":
            source(primary, manifest)  # authenticate unchanged targets and replay paths
        if value is not None and (manifest.status == "integrated" or reservation
                and manager._branch_head(primary, value["intent"]["branch"]) == reservation.get("integration_head")):
            return value  # reconcile a promotion; never rebuild it
        remote = resolve_remote_default(primary, remote=policy["remote"])
        url_sha = hashlib.sha256(manager._git(primary, "remote", "get-url", policy["remote"]).encode()).hexdigest()
        if value is None:
            branch, path = "delivery/" + name, manager.checked_worktree_parent(primary) / (name + "-delivery")
            require(manager._branch_head(primary, branch) is None and not path.exists() and not path.is_symlink()
                    and not any(r.branch == branch or Path(r.path) == path for r in manager.list_worktrees(primary)),
                    "fresh delivery branch or checkout already exists")
            require(not manager._git(primary, "ls-remote", "origin", "refs/heads/" + branch),
                    "fresh delivery branch already exists remotely")
            intent = {"run_dir": str(run_dir), "policy_sha256": digest(policy), "name": name,
                      "branch": branch, "checkout": str(path), "remote": remote,
                      "remote_url_sha256": url_sha, "generation": 1, "previous": None}
            value = _publish(primary, name, intent, "planned")
        item = value["intent"]
        require(item["remote_url_sha256"] == url_sha, "delivery remote identity changed")
        if value["status"] == "planned":
            path = Path(item["checkout"])
            if not path.exists():
                head = manager._branch_head(primary, item["branch"])
                require(head in {None, item["remote"]["default_head"]}, "delivery creation ref drifted")
                args = ["worktree", "add"]
                if head is None:
                    args += ["-b", item["branch"], str(path), item["remote"]["default_head"]]
                else:
                    args += [str(path), item["branch"]]
                manager._git(primary, *args)
            _identity(primary, value, {item["remote"]["default_head"]})
            value = _publish(primary, name, item, "ready")
        if value["status"] == "refreshing":
            previous = read(run_dir / "aggregation/delivery-targets" / (item["previous"] + ".json"))
            _identity(primary, value, {previous["remote"]["default_head"], item["remote"]["default_head"]})
            promote_ff_only(Path(item["checkout"]), expected_branch=item["branch"],
                            expected_base=previous["remote"]["default_head"], target=item["remote"]["default_head"])
            value = _publish(primary, name, item, "ready")
        if remote != item["remote"]:
            require({k: v for k, v in remote.items() if k != "default_head"}
                    == {k: v for k, v in item["remote"].items() if k != "default_head"}
                    and manager._is_ancestor(primary, item["remote"]["default_head"], remote["default_head"]),
                    "remote default was renamed or rewritten; preserve delivery for recovery")
            _identity(primary, value, {item["remote"]["default_head"]})
            for p in list((run_dir / "aggregation/operations").glob("*.json")) + list((run_dir / "aggregation/gates").glob("*.json")):
                prior = read(p)
                if reservation and prior.get("target", {}).get("reservation") == reservation["token"]:
                    require(prior.get("status", "verified") == "verified" and prior.get("outcome") == "passed",
                            "failed or interrupted acceptance needs its corrective owner")
            successor = {**item, "generation": item["generation"] + 1,
                         "previous": digest(item), "remote": remote}
            value = _publish(primary, name, successor, "refreshing")
            promote_ff_only(Path(item["checkout"]), expected_branch=item["branch"],
                            expected_base=item["remote"]["default_head"], target=remote["default_head"])
            value = _publish(primary, name, successor, "ready")
        return value


def verify_current(primary, name):
    value = load(primary, name)
    if value is None:
        return
    from git_promotion import verify_remote_default
    item = value["intent"]
    import worktree_manager as manager
    _identity(primary, value, {item["remote"]["default_head"]})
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


def checkout(primary, path):
    """Canonical guard shared by commit, anchor and publication consumers."""
    root = _path(primary, "probe").parent
    for p in root.glob("*.json"):
        value = load(primary, p.stem)
        item = value["intent"]
        if Path(item["checkout"]) != path:
            continue
        if value["status"] != "released":
            return {"status": "owned", "name": p.stem}
        from workflow_automatic import verify_delivery
        proof = verify_delivery(Path(item["run_dir"]))
        import worktree_manager as manager
        _identity(primary, value, {manager._branch_head(primary, item["branch"])}, clean=False)
        require(manager._git(path, "symbolic-ref", "--short", "HEAD") == item["branch"]
                and manager._is_ancestor(primary, proof["delivered_head"], manager._git(path, "rev-parse", "HEAD")),
                "released delivery checkout changed identity")
        return {"status": "released", "name": p.stem, "branch": item["branch"],
                "delivered_head": proof["delivered_head"]}
    return None
