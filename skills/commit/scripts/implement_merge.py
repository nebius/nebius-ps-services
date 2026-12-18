"""Scoped three-way merge effects owned by the existing Implement transaction.

There is no standalone entry point or authority here. The caller holds the
repository lock and has validated the current task, slice and reservation.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile


SCHEMA = "commit-transaction.implement-merge.v1"


def _fail(tx, message):
    raise tx.TransactionError(message, "scope_changed")


def _selected(name, scopes):
    return any(name == scope or name.startswith(scope + "/") for scope in scopes)


def _journal(path):
    return path.with_suffix(".merge") / "plan.json"


def require_unplanned(tx, path):
    journal = _journal(path)
    if journal.exists() or journal.is_symlink():
        _fail(tx, "merge planning freezes the exact registration manifest")


@contextmanager
def _index(tx, root, directory, tree):
    tx._secure_directory(directory, create=True)
    descriptor, name = tempfile.mkstemp(prefix="merge-index-", dir=directory)
    os.close(descriptor)
    index = Path(name)
    index.unlink()
    environment = tx._git_environment(root)
    environment["GIT_INDEX_FILE"] = str(index)
    try:
        tx._run_git(root, ("read-tree", tree), env=environment)
        yield environment
    finally:
        index.unlink(missing_ok=True)


def _rows(tx, root, *, env=None):
    return tx._run_git(root, ("ls-files", "--stage", "-z"), env=env).stdout


def _tree_rows(tx, root, tree, scopes):
    result = {}
    for row in tx._run_git(root, ("ls-tree", "-r", "-z", tree)).stdout.split(b"\0"):
        if not row:
            continue
        metadata, name = row.split(b"\t", 1)
        name = os.fsdecode(name)
        if not _selected(name, scopes):
            continue
        tx._implement._path(name)
        mode, kind, oid = metadata.decode("ascii").split()
        if kind != "blob" or mode not in {"100644", "100755", "120000"}:
            _fail(tx, "selected merge contains unsupported tree entries")
        result[name] = row
    return result


def _remove_rows(names, object_length):
    zero = b"0" * object_length
    return b"".join(b"0 " + zero + b"\t" + os.fsencode(name) + b"\0" for name in sorted(names))


def _conflict_rows(conflicts, object_length):
    result = _remove_rows({row["path"] for row in conflicts}, object_length)
    for row in conflicts:
        metadata = " ".join((row["mode"], row["oid"], str(row["stage"]))).encode("ascii")
        result += metadata + b"\t" + os.fsencode(row["path"]) + b"\0"
    return result


def _parse(tx, result, scopes, paths):
    if result.returncode not in {0, 1}:
        _fail(tx, "tree merge failed before candidate effects")
    parts = result.stdout.split(b"\0")
    tree = parts.pop(0).decode("ascii")
    if not tx._valid_object(tree):
        _fail(tx, "tree merge returned an invalid object")
    conflicts = []
    all_conflicts = set()
    while parts and parts[0]:
        metadata, name = parts.pop(0).split(b"\t", 1)
        mode, oid, stage = metadata.decode("ascii").split()
        name = os.fsdecode(name)
        all_conflicts.add(name)
        if _selected(name, scopes):
            if name not in paths or mode not in {"100644", "100755"} or stage not in {"1", "2", "3"}:
                _fail(tx, "selected merge conflict requires a supported exact file scope")
            if not tx._valid_object(oid):
                _fail(tx, "merge conflict object is invalid")
            conflicts.append({"path": name, "mode": mode, "oid": oid, "stage": int(stage)})
    if parts:
        parts.pop(0)
    explained = set()
    while parts and any(parts):
        count = int(parts.pop(0))
        if not 1 <= count <= 4096 or len(parts) < count + 2:
            _fail(tx, "merge conflict description is unsupported")
        names = [os.fsdecode(parts.pop(0)) for _ in range(count)]
        kind = parts.pop(0).decode("ascii")
        parts.pop(0)  # Human prose is neither parsed nor executed.
        selected = {name for name in names if _selected(name, scopes)}
        if not kind.startswith("CONFLICT") or not selected:
            continue
        if (selected != set(names) or not selected <= all_conflicts
                or kind not in {"CONFLICT (contents)", "CONFLICT (add/add)"}):
            _fail(tx, "selected merge conflict requires explicit reconciliation before integration")
        explained.update(selected)
    selected_conflicts = {row["path"] for row in conflicts}
    if result.returncode == 1 and not all_conflicts:
        _fail(tx, "tree merge has unresolved structural conflicts")
    if selected_conflicts != explained or (result.returncode == 0 and all_conflicts):
        _fail(tx, "tree merge conflict inventory is inconsistent")
    return tree, conflicts


def _project(tx, root, directory, head, merged, scopes, paths, conflicts):
    before = _tree_rows(tx, root, head, scopes)
    after = _tree_rows(tx, root, merged, scopes)
    for conflict in conflicts:
        row = after.get(conflict["path"], b"")
        if not row.startswith((b"100644 ", b"100755 ")):
            _fail(tx, "selected conflict is not a regular merged file")
    with _index(tx, root, directory, head) as environment:
        head_index = tx._digest_bytes(_rows(tx, root, env=environment))
        payload = _remove_rows(before, len(head)) + b"\0".join(after.values())
        if after:
            payload += b"\0"
        if payload:
            tx._run_git(root, ("update-index", "-z", "--index-info"), env=environment, input=payload)
        tree = tx._run_git(root, ("write-tree",), env=environment).stdout.decode().strip()
        changed = {os.fsdecode(name) for name in tx._run_git(
            root, ("diff", "--name-only", "--no-renames", "-z", head, tree)).stdout.split(b"\0") if name}
        if not changed <= set(paths):
            _fail(tx, "merge contains project changes outside the exact reviewed scope")
        tree_index = tx._digest_bytes(_rows(tx, root, env=environment))
        if conflicts:
            tx._run_git(root, ("update-index", "-z", "--index-info"), env=environment,
                        input=_conflict_rows(conflicts, len(head)))
        conflict_index = tx._digest_bytes(_rows(tx, root, env=environment))
    return tree, {"head": head_index, "tree": tree_index, "conflicts": conflict_index}


def _load(tx, root, path, record):
    journal = _journal(path)
    if not tx._safe_private_file(journal, tx._transaction_root(tx._common_dir(root))):
        _fail(tx, "merge plan is unavailable; preparation cannot adopt unowned merge effects")
    value = tx._load_json(journal, "merge plan")
    keys = {"schema", "registration_sha256", "head", "parents", "scopes", "merged_tree", "tree",
            "conflicts", "indexes", "remainder", "phase"}
    if (set(value) != keys or value["schema"] != SCHEMA
            or value["registration_sha256"] != tx._implement._registration_sha(tx, record)
            or value["head"] != record["identity"]["head"] or value["parents"] != record["merge_parents"]
            or value["phase"] not in {"planned", "initialized", "tree-applied", "complete"}
            or any(not tx._valid_object(value[key]) for key in ("head", "tree", "merged_tree"))
            or not isinstance(value["conflicts"], list)
            or not isinstance(value["indexes"], dict) or set(value["indexes"]) != {"head", "tree", "conflicts"}
            or any(not tx._valid_digest(digest) for digest in value["indexes"].values())
            or not isinstance(value["remainder"], dict) or set(value["remainder"]) != {"index", "source"}
            or any(not tx._valid_digest(digest) for digest in value["remainder"].values())):
        _fail(tx, "merge plan identity or state changed")
    tx._implement._scope(tx, value["scopes"])
    for row in value["conflicts"]:
        if (not isinstance(row, dict) or set(row) != {"path", "mode", "oid", "stage"}
                or row["path"] not in record["paths"] or row["mode"] not in {"100644", "100755"}
                or not tx._valid_object(row["oid"]) or type(row["stage"]) is not int
                or row["stage"] not in {1, 2, 3}):
            _fail(tx, "merge plan conflict inventory changed")
    tree, indexes = _project(tx, root, journal.parent, value["head"], value["merged_tree"],
                             value["scopes"], record["paths"], value["conflicts"])
    if tree != value["tree"] or indexes != value["indexes"]:
        _fail(tx, "merge plan no longer matches its scoped projection")
    return value


def _preserved(tx, root, record, plan):
    if tx._implement._remainder(tx, root, record["paths"]) != plan["remainder"]:
        _fail(tx, "unselected merge remainder changed; refusing to overwrite it")


def _working_matches(tx, root, directory, tree):
    with _index(tx, root, directory, tree) as environment:
        return tx._run_git(root, ("diff", "--quiet", "--exit-code"), env=environment, check=False).returncode == 0


def _untracked_collisions(tx, root, paths):
    # Do not use --exclude-standard: ignored files also belong to their owner.
    names = tx._run_git(root, ("ls-files", "--others", "-z")).stdout.split(b"\0")
    for raw in names:
        if not raw:
            continue
        name = os.fsdecode(raw)
        if any(name == path or name.startswith(path + "/") or path.startswith(name + "/") for path in paths):
            _fail(tx, "untracked or ignored files collide with the exact merge scope")


def require_complete(tx, root, path, record):
    plan = _load(tx, root, path, record)
    if plan["phase"] != "complete":
        _fail(tx, "merge application is incomplete; replay its owner before preparation")
    _preserved(tx, root, record, plan)


def merge(tx, root, path, record, task):
    marker = tx._git_state_path(root, "MERGE_HEAD")
    journal = _journal(path)
    if not journal.exists() and not journal.is_symlink():
        if record["state"] != "REGISTERED" or marker.exists():
            _fail(tx, "unowned merge state has no preservation plan")
        tx._safety_checks(root, allow_default_branch=False)
        if tx._status(root):
            _fail(tx, "start integration from a clean owned candidate")
        _untracked_collisions(tx, root, record["paths"])
        original_index = tx._implement._index_sha(tx, root)
        remainder = tx._implement._remainder(tx, root, record["paths"])
        head = record["identity"]["head"]
        merged, conflicts = _parse(tx, tx._run_git(
            root, ("merge-tree", "--write-tree", "--messages", "-z", head, *record["merge_parents"]),
            check=False), task["scopes"], record["paths"])
        tree, indexes = _project(tx, root, journal.parent, head, merged,
                                 task["scopes"], record["paths"], conflicts)
        if (tx._git_text(root, "rev-parse", "HEAD") != head or tx._status(root)
                or original_index != tx._implement._index_sha(tx, root)
                or remainder != tx._implement._remainder(tx, root, record["paths"])):
            _fail(tx, "candidate changed during merge planning")
        plan = {"schema": SCHEMA, "registration_sha256": tx._implement._registration_sha(tx, record),
                "head": head, "parents": record["merge_parents"], "scopes": task["scopes"],
                "merged_tree": merged, "tree": tree, "conflicts": conflicts, "indexes": indexes,
                "remainder": remainder, "phase": "planned"}
        tx._atomic_json(journal, plan)
    plan = _load(tx, root, path, record)
    if plan["scopes"] != task["scopes"]:
        _fail(tx, "merge project scope changed")
    _preserved(tx, root, record, plan)
    if plan["phase"] == "planned":
        if not marker.exists():
            tx._safety_checks(root, allow_default_branch=False)
            if tx._status(root):
                _fail(tx, "candidate changed before merge initialization")
            _untracked_collisions(tx, root, record["paths"])
            tx._atomic_json(path, {**record, "state": "MERGING"})
            tx._run_git(root, ("merge", "--strategy=ours", "--no-commit", "--no-ff", "--no-squash",
                              "--no-autostash", "--no-overwrite-ignore", *record["merge_parents"]), check=False)
        if (not marker.is_file() or marker.read_text().split() != record["merge_parents"]
                or tx._git_text(root, "rev-parse", "HEAD") != plan["head"]):
            _fail(tx, "merge initialization did not establish its exact recorded parents")
        if (tx._digest_bytes(_rows(tx, root)) != plan["indexes"]["head"]
                or not _working_matches(tx, root, journal.parent, plan["head"])):
            _fail(tx, "merge initialization changed the candidate")
        _preserved(tx, root, record, plan)
        plan = {**plan, "phase": "initialized"}
        tx._atomic_json(journal, plan)
    if not marker.is_file() or marker.read_text().split() != record["merge_parents"]:
        _fail(tx, "merge parents changed during application")
    if plan["phase"] == "initialized":
        observed = tx._digest_bytes(_rows(tx, root))
        if observed == plan["indexes"]["head"] and _working_matches(tx, root, journal.parent, plan["head"]):
            _untracked_collisions(tx, root, record["paths"])
            tx._run_git(root, ("read-tree", "-m", "-u", plan["head"], plan["tree"]))
        if (tx._digest_bytes(_rows(tx, root)) != plan["indexes"]["tree"]
                or not _working_matches(tx, root, journal.parent, plan["tree"])):
            _fail(tx, "merge tree application is uncertain or changed; preserved for review")
        _preserved(tx, root, record, plan)
        plan = {**plan, "phase": "tree-applied"}
        tx._atomic_json(journal, plan)
    if plan["phase"] == "tree-applied":
        if not _working_matches(tx, root, journal.parent, plan["tree"]):
            _fail(tx, "merge files changed before conflict publication")
        observed = tx._digest_bytes(_rows(tx, root))
        if observed == plan["indexes"]["tree"] and plan["conflicts"]:
            tx._run_git(root, ("update-index", "-z", "--index-info"),
                        input=_conflict_rows(plan["conflicts"], len(plan["head"])))
        if tx._digest_bytes(_rows(tx, root)) != plan["indexes"]["conflicts"]:
            _fail(tx, "merge conflict publication is uncertain or changed")
        _preserved(tx, root, record, plan)
        plan = {**plan, "phase": "complete"}
        tx._atomic_json(journal, plan)
    require_complete(tx, root, path, record)
    conflicts = tx._git_text(root, "diff", "--name-only", "--diff-filter=U")
    return {"status": "conflicts" if conflicts else "merged-uncommitted", "worktree": str(root)}
