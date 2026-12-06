"""Receipt-bound local slice commits for native Implement worktrees.

Private adapter of commit_transaction, never a standalone authorization entry.
No scheduler, worktree creation, installation or cleanup lives here.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile


TASK = "commit-transaction.implement-task.v1"
SLICE = "commit-transaction.implement-slice.v1"
OWNER = "commit-transaction.implement-owner.v1"
RESERVATION = "commit-transaction.implement-reservation.v1"
MAX_PATH_BYTES = 96 * 1024
ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,95}\Z")


def _fail(tx, message, code="scope_changed"):
    raise tx.TransactionError(message, code)


def _path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError("invalid literal path")
    p = Path(value)
    if p.is_absolute() or any(part in {"", ".", "..", ".git"} for part in value.split("/")):
        raise ValueError("path must be exact and repository relative")
    if value.startswith(":") or any(char in value for char in "*?["):
        raise ValueError("pathspec expansion is forbidden")
    return value


def _scope(tx, value):
    try:
        if not isinstance(value, list) or not value or value != sorted(set(value)):
            raise ValueError("scope must be a sorted unique nonempty list")
        result = [_path(p) for p in value]
        if sum(len(os.fsencode(p)) + 1 for p in result) > MAX_PATH_BYTES:
            raise ValueError("scope exceeds bounded argument size")
        return result
    except (TypeError, ValueError) as exc:
        _fail(tx, str(exc))


def _directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or path.is_symlink() or path.resolve() != path:
        raise ValueError("worktree directory is redirected")
    return [info.st_dev, info.st_ino]


def _receipt(tx, root, session, digest):
    path = tx.expected_authorization_path(root, session).with_name("intent.json")
    private = tx._transaction_root(tx._common_dir(root))
    if not tx._safe_private_file(path, private):
        _fail(tx, "current root receipt is unavailable")
    receipt = tx._load_json(path, "root receipt")
    identity = tx._identity(root)
    expected = {
        "schema": "commit-transaction.intent.v1",
        **{k: identity[k] for k in ("repo_root", "worktree", "common_dir", "ref")},
        "base_head": identity["head"],
        "session_sha256": tx._digest_text(session),
    }
    if (set(receipt) != {*expected, "turn_sha256", "prompt_sha256"}
            or any(receipt.get(k) != v for k, v in expected.items())
            or any(not tx._valid_digest(receipt.get(k)) for k in ("turn_sha256", "prompt_sha256"))
            or tx._digest_bytes(tx._stable_json(receipt)) != digest):
        _fail(tx, "root receipt does not match Implement intake")
    return receipt, identity


def _owner_path(task_path):
    return task_path.with_suffix(".owner.json")


def _load_task(tx, arguments, *, allow_foreign_owner=False, allow_closed=False):
    origin = tx._canonical_repo(arguments.origin_root)
    private = tx._transaction_root(tx._common_dir(origin))
    path = Path(arguments.task)
    if not tx._safe_private_file(path, private):
        _fail(tx, "Implement task is unavailable or unsafe")
    task = tx._load_json(path, "Implement task")
    keys = {"schema", "origin", "origin_directory", "origin_session_sha256", "receipt_sha256",
            "plan_sha256", "scopes", "allowed_slices", "human_capture_authorized"}
    if (set(task) != keys or task["schema"] != TASK
            or not isinstance(task["origin"], dict)
            or task["origin"].get("worktree") != str(origin)
            or task["origin"].get("common_dir") != str(tx._common_dir(origin))
            or task["origin_directory"] != _directory(origin)
            or not tx._valid_digest(task["origin_session_sha256"])
            or not tx._valid_digest(task["receipt_sha256"])
            or not tx._valid_digest(task["plan_sha256"])
            or type(task["human_capture_authorized"]) is not bool
            or path != private / "implement" / task["origin_session_sha256"] / (task["receipt_sha256"] + ".json")):
        _fail(tx, "Implement task identity changed")
    _scope(tx, task["scopes"])
    _slice_ids(tx, task["allowed_slices"])
    owner_path = _owner_path(path)
    if not tx._safe_private_file(owner_path, private):
        _fail(tx, "Implement owner record is unavailable")
    owner = tx._load_json(owner_path, "Implement owner")
    if (set(owner) != {"schema", "task_sha256", "session_sha256", "receipt_sha256", "state", "predecessor_sha256"}
            or owner["schema"] != OWNER or owner["task_sha256"] != tx._digest_bytes(tx._stable_json(task))
            or owner["state"] not in {"ACTIVE", "CLOSED"}
            or not tx._valid_digest(owner["session_sha256"])
            or not tx._valid_digest(owner["receipt_sha256"])
            or (owner["predecessor_sha256"] is not None and not tx._valid_digest(owner["predecessor_sha256"]))):
        _fail(tx, "Implement owner record changed")
    if owner["state"] != "ACTIVE" and not allow_closed:
        _fail(tx, "Implement task is closed", "task_closed")
    if not allow_foreign_owner and owner["session_sha256"] != tx._digest_text(arguments.session_id):
        _fail(tx, "resume the task with current root intent before taking ownership")
    return origin, path, task, owner


def _slice_path(task_path, slice_id):
    if not ID.fullmatch(slice_id):
        raise ValueError("invalid slice identifier")
    return task_path.with_suffix(".slices") / (slice_id + ".json")


def _slice_ids(tx, value):
    if (not isinstance(value, list) or not value or len(value) > 4096
            or any(not isinstance(item, str) or not ID.fullmatch(item) for item in value)
            or value != sorted(set(value))):
        _fail(tx, "allowed slice identifiers must be finite, sorted and unique")
    return value


def _registration_sha(tx, record):
    return tx._digest_bytes(tx._stable_json({k: v for k, v in record.items() if k not in {"state", "claim"}}))


def _validate_record(tx, record):
    if (not isinstance(record, dict)
            or set(record) != {"schema", "task_sha256", "slice_id", "identity", "directory", "paths", "human_capture", "merge_parents", "state", "claim"}
            or record["schema"] != SLICE or not tx._valid_digest(record["task_sha256"])
            or not isinstance(record["slice_id"], str) or not ID.fullmatch(record["slice_id"])
            or type(record["human_capture"]) is not bool
            or not isinstance(record["directory"], list) or len(record["directory"]) != 2
            or any(type(v) is not int or v < 0 for v in record["directory"])
            or not isinstance(record["identity"], dict)
            or set(record["identity"]) != {"repo_root", "worktree", "common_dir", "ref", "branch", "head"}
            or any(not isinstance(v, str) or not v for v in record["identity"].values())
            or not tx._valid_object(record["identity"]["head"])
            or record["state"] not in {"REGISTERED", "MERGING", "PREPARED", "STAGED", "COMMITTED", "NOOP", "REVIEW_REQUIRED"}
            or not isinstance(record["merge_parents"], list) or len(record["merge_parents"]) > 1
            or any(not tx._valid_object(p) for p in record["merge_parents"])
            or (record["human_capture"] and record["merge_parents"])):
        _fail(tx, "slice registration schema is invalid")
    _scope(tx, record["paths"])
    claim = record["claim"]
    if record["state"] in {"REGISTERED", "MERGING"}:
        if claim is not None:
            _fail(tx, "registered slice cannot contain an execution claim")
        return
    if (not isinstance(claim, dict)
            or set(claim) != {"candidate", "index_before_sha256", "index_after", "remainder", "token_sha256", "registration_sha256", "attempted", "result"}
            or any(not tx._valid_object(claim[k]) for k in ("candidate", "index_after"))
            or not tx._valid_digest(claim["index_before_sha256"])
            or not tx._valid_digest(claim["token_sha256"])
            or claim["registration_sha256"] != _registration_sha(tx, record)
            or type(claim["attempted"]) is not bool
            or not isinstance(claim["remainder"], dict) or set(claim["remainder"]) != {"index", "source"}
            or any(not tx._valid_digest(v) for v in claim["remainder"].values())
            or (record["state"] in {"STAGED", "COMMITTED", "REVIEW_REQUIRED"} and not claim["attempted"])
            or (record["state"] in {"PREPARED", "NOOP"} and claim["attempted"])):
        _fail(tx, "slice claim schema or registration binding is invalid")
    if record["state"] == "COMMITTED":
        result = claim["result"]
        if (not isinstance(result, dict) or set(result) != {"commit", "tree", "branch"}
                or not tx._valid_object(result["commit"]) or result["tree"] != claim["candidate"]
                or result["branch"] != record["identity"]["branch"]):
            _fail(tx, "slice committed result is invalid")
    elif claim["result"] is not None:
        _fail(tx, "uncommitted slice cannot contain a result")


def _reservation_path(tx, root):
    return tx._transaction_root(tx._common_dir(root)) / "implement-reservations" / (tx._ref_key(tx._identity(root)["ref"]) + ".json")


def assert_unreserved(tx, root):
    path = _reservation_path(tx, root)
    if path.exists() or path.is_symlink():
        _fail(tx, "an Implement slice owns this ref; finish its exact transaction first")


def _assert_root_unclaimed(tx, root):
    path = tx.expected_claim_path(root)
    if path.exists() or path.is_symlink():
        if not tx._safe_private_file(path, tx._transaction_root(tx._common_dir(root))):
            _fail(tx, "existing commit claim is unsafe")
        if tx._load_json(path, "existing commit claim").get("state") not in {"COMMITTED", "STALE"}:
            _fail(tx, "another commit transaction owns the execution ref")


def _reservation(tx, root, path, record):
    return {"schema": RESERVATION, "slice": str(path), "registration_sha256": _registration_sha(tx, record),
            "task_sha256": record["task_sha256"], "ref": record["identity"]["ref"], "worktree": str(root)}


def _require_reservation(tx, root, path, record):
    reservation = _reservation_path(tx, root)
    if (not tx._safe_private_file(reservation, tx._transaction_root(tx._common_dir(root)))
            or tx._load_json(reservation, "Implement reservation") != _reservation(tx, root, path, record)):
        _fail(tx, "Implement execution reservation changed")


def _release(tx, root, path, record, *, terminal_retry=False):
    reservation = _reservation_path(tx, root)
    if reservation.exists():
        if terminal_retry:
            if not tx._safe_private_file(reservation, tx._transaction_root(tx._common_dir(root))):
                _fail(tx, "Implement reservation is unsafe")
            value = tx._load_json(reservation, "Implement reservation")
            if value.get("slice") != str(path):
                return  # A subsequent slice owns the ref; preserve its reservation.
        _require_reservation(tx, root, path, record)
        reservation.unlink()
        tx._fsync_directory(reservation.parent)


def _registered(tx, root, common):
    if tx._common_dir(root) != common:
        _fail(tx, "execution worktree belongs to another repository")
    records = tx._run_git(root, ("worktree", "list", "--porcelain", "-z")).stdout.split(b"\0\0")
    matches = []
    for record in records:
        row = dict(line.partition(b" ")[::2] for line in record.split(b"\0") if line)
        if row.get(b"worktree") == os.fsencode(root):
            matches.append(row)
    identity = tx._identity(root)
    if (len(matches) != 1 or matches[0].get(b"branch") != identity["ref"].encode()
            or matches[0].get(b"HEAD") != identity["head"].encode()
            or b"prunable" in matches[0]):
        _fail(tx, "native worktree registration changed")
    return identity


def _safety(tx, root, record, *, resolving=False):
    expected = record["merge_parents"]
    if expected:
        marker = tx._git_state_path(root, "MERGE_HEAD")
        if not marker.is_file() or marker.read_text().split() != expected:
            _fail(tx, "merge state does not match the registered parent")
    tx._safety_checks(root, allow_default_branch=False, permitted_merge_parents=tuple(expected),
                      permit_unmerged=bool(expected) and resolving)


def _check_paths(tx, root, paths, scopes, *, allow_unmerged=False):
    for name in paths:
        if not any(name == prefix or name.startswith(prefix + "/") for prefix in scopes):
            _fail(tx, "slice paths exceed the accepted project scope")
        path = root / name
        for ancestor in path.parents:
            if ancestor == root:
                break
            if ancestor.is_symlink():
                _fail(tx, "scope traverses a symlink ancestor")
        if path.exists() and path.is_dir() and not path.is_symlink():
            _fail(tx, "scope must list files, never directories")
    for row in tx._run_git(root, ("ls-files", "-v", "-z")).stdout.split(b"\0"):
        if row and (row[:1].islower() or row[:1] == b"S"):
            _fail(tx, "assume-unchanged and sparse index entries are unsupported")
    if tx._git_text(root, "rev-parse", "--shared-index-path"):
        _fail(tx, "split indexes are unsupported for scoped commits")
    entries = tx._run_git(root, ("ls-files", "--stage", "-z")).stdout.split(b"\0")
    if any(row.startswith(b"160000 ") or (not allow_unmerged and row and row.split(b"\t", 1)[0].split()[-1] != b"0") for row in entries):
        _fail(tx, "submodules and unmerged index entries are unsupported")


def _preview(tx, root, directory, paths, *, real_index=False):
    tx._secure_directory(directory, create=True)
    fd, name = tempfile.mkstemp(prefix="implement-index-", dir=directory)
    os.close(fd)
    index = Path(name)
    try:
        index.unlink()
        env = tx._git_environment(root)
        env["GIT_INDEX_FILE"] = str(index)
        if real_index:
            source_index = tx._index_path(root)
            metadata = source_index.stat()
            tx.shutil.copyfile(source_index, index)
            os.utime(index, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
        else:
            tx._run_git(root, ("read-tree", "HEAD"), env=env)
        _stage_present(tx, root, paths, env=env)
        result = tx._run_git(root, ("diff", "--cached", "--check"), env=env, check=False)
        if result.returncode:
            _fail(tx, "scoped candidate fails diff check")
        return tx._run_git(root, ("write-tree",), env=env).stdout.decode().strip()
    finally:
        index.unlink(missing_ok=True)


def _stage_present(tx, root, paths, *, env=None):
    indexed = {os.fsdecode(p) for p in tx._run_git(root, ("ls-files", "-z"), env=env).stdout.split(b"\0") if p}
    present = [p for p in paths if p in indexed or os.path.lexists(root / p)]
    if present:
        tx._run_git(root, ("--literal-pathspecs", "add", "-A", "--", *present), env=env)


def _index_sha(tx, root):
    path = tx._index_path(root)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        return tx._digest_bytes(stream.read())


def _index_matches(tx, root, claim):
    if _index_sha(tx, root) == claim["index_before_sha256"]:
        return True
    try:
        return tx._index_tree(root) == claim["index_after"]
    except tx.TransactionError:
        return False


def _remainder(tx, root, paths):
    selected = set(paths)
    index = []
    for entry in tx._run_git(root, ("ls-files", "--stage", "-z")).stdout.split(b"\0"):
        if entry and os.fsdecode(entry.split(b"\t", 1)[1]) not in selected:
            index.append(entry)
    digest = hashlib.sha256()
    names = {os.fsdecode(p) for p in tx._run_git(root, ("ls-files", "--cached", "--others", "--exclude-standard", "-z")).stdout.split(b"\0") if p}
    for name in sorted(names - selected):
        path = root / name
        digest.update(os.fsencode(name) + b"\0")
        for parent in path.parents:
            if parent == root:
                break
            if parent.is_symlink():
                _fail(tx, "unselected source traverses a symlink")
        try:
            before = path.lstat()
        except FileNotFoundError:
            digest.update(b"absent\0")
            continue
        digest.update(str(stat.S_IMODE(before.st_mode)).encode() + b"\0")
        if stat.S_ISLNK(before.st_mode):
            digest.update(b"link\0" + os.fsencode(os.readlink(path)) + b"\0")
            continue
        if not stat.S_ISREG(before.st_mode):
            _fail(tx, "unselected source contains unsupported file types")
        content = hashlib.sha256()
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            opened = os.fstat(stream.fileno())
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                content.update(chunk)
            after = os.fstat(stream.fileno())
        def identity(s):
            return (s.st_dev, s.st_ino, s.st_size, s.st_mode, s.st_mtime_ns, s.st_ctime_ns)
        if identity(before) != identity(opened) or identity(opened) != identity(after) or identity(after) != identity(path.lstat()):
            _fail(tx, "unselected source changed during observation", "candidate_changed")
        digest.update(content.digest())
    return {"index": tx._digest_bytes(b"\0".join(index)), "source": digest.hexdigest()}


def begin(tx, args):
    root = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(root)):
        receipt, identity = _receipt(tx, root, args.session_id, args.intent_sha256)
        scopes = _scope(tx, sorted(args.project_scope))
        if not tx._valid_digest(args.plan_sha256):
            _fail(tx, "accepted plan digest is invalid")
        path = tx._transaction_root(tx._common_dir(root)) / "implement" / tx._digest_text(args.session_id) / (args.intent_sha256 + ".json")
        task = {"schema": TASK, "origin": identity, "origin_directory": _directory(root),
                "origin_session_sha256": tx._digest_text(args.session_id), "receipt_sha256": args.intent_sha256,
                "plan_sha256": args.plan_sha256, "scopes": scopes,
                "allowed_slices": _slice_ids(tx, sorted(args.allow_slice)),
                "human_capture_authorized": bool(args.allow_human_capture)}
        if path.exists():
            if tx._load_json(path, "Implement task") != task:
                _fail(tx, "Implement task scope cannot change")
        else:
            tx._atomic_json(path, task)
        owner_path = _owner_path(path)
        owner = {"schema": OWNER, "task_sha256": tx._digest_bytes(tx._stable_json(task)),
                 "session_sha256": tx._digest_text(args.session_id), "receipt_sha256": args.intent_sha256,
                 "state": "ACTIVE", "predecessor_sha256": None}
        if not owner_path.exists():
            tx._atomic_json(owner_path, owner)
        elif tx._load_json(owner_path, "Implement owner") != owner:
            _fail(tx, "existing task ownership cannot be reopened")
        return {"status": "active", "task": str(path), "task_sha256": owner["task_sha256"]}


def resume(tx, args):
    root = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(root)):
        origin, task_path, task, owner = _load_task(tx, args, allow_foreign_owner=True)
        _receipt(tx, origin, args.session_id, args.intent_sha256)
        if not args.quiescence_verified:
            _fail(tx, "prior owner and jobs must be reconciled before transfer")
        if tx._digest_bytes(tx._stable_json(owner)) != args.expected_owner_sha256:
            _fail(tx, "task owner changed")
        updated = {**owner, "session_sha256": tx._digest_text(args.session_id),
                   "receipt_sha256": args.intent_sha256, "predecessor_sha256": args.expected_owner_sha256}
        tx._atomic_json(_owner_path(task_path), updated)
        return {"status": "active", "owner_sha256": tx._digest_bytes(tx._stable_json(updated))}


def register(tx, args):
    origin = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(origin)):
        origin, task_path, task, owner = _load_task(tx, args)
        root = tx._canonical_repo(args.worktree)
        identity = _registered(tx, root, tx._common_dir(origin))
        if root == origin and not (task["human_capture_authorized"] and args.human_capture):
            _fail(tx, "human checkout is not an ordinary execution worktree")
        if root != origin and args.human_capture:
            _fail(tx, "human capture target differs from the origin")
        tx._safety_checks(root, allow_default_branch=False)
        if identity["head"] != args.expected_head:
            _fail(tx, "slice predecessor changed", "history_changed")
        manifest = Path(args.paths)
        if not tx._safe_private_file(manifest, manifest.parent):
            _fail(tx, "scope manifest is unsafe")
        value = tx._load_json(manifest, "scope manifest")
        if set(value) != {"paths"}:
            _fail(tx, "scope manifest must contain only exact paths")
        paths = _scope(tx, value["paths"])
        _check_paths(tx, root, paths, task["scopes"])
        parents = args.merge_parent or []
        if len(parents) > 1 or any(not tx._valid_object(p) for p in parents) or (parents and root == origin):
            _fail(tx, "merge allowance requires one exact parent and an isolated worktree")
        for parent in parents:
            if tx._git_text(root, "rev-parse", "--verify", parent + "^{commit}") != parent:
                _fail(tx, "merge parent is not an exact existing commit")
            if tx._run_git(root, ("merge-base", "--is-ancestor", parent, identity["head"]), check=False).returncode == 0:
                _fail(tx, "merge parent is already integrated; no merge allowance is needed")
        if args.slice_id not in task["allowed_slices"]:
            _fail(tx, "slice is outside the finite accepted plan allowances")
        path = _slice_path(task_path, args.slice_id)
        record = {"schema": SLICE, "task_sha256": tx._digest_bytes(tx._stable_json(task)),
                  "slice_id": args.slice_id, "identity": identity, "directory": _directory(root),
                  "paths": paths, "human_capture": bool(args.human_capture), "merge_parents": parents,
                  "state": "REGISTERED", "claim": None}
        if path.exists():
            existing = tx._load_json(path, "slice registration")
            _validate_record(tx, existing)
            if any(existing.get(k) != v for k, v in record.items() if k not in {"state", "claim"}):
                _fail(tx, "slice registration cannot change")
            if existing["state"] not in {"COMMITTED", "NOOP"}:
                reservation = _reservation_path(tx, root)
                if not reservation.exists():
                    _assert_root_unclaimed(tx, root)
                    tx._atomic_json(reservation, _reservation(tx, root, path, existing))
                _require_reservation(tx, root, path, existing)
            return {"status": existing["state"].lower(), "slice": str(path)}
        assert_unreserved(tx, root)
        _assert_root_unclaimed(tx, root)
        for sibling in path.parent.glob("*.json"):
            other = tx._load_json(sibling, "slice registration")
            if other.get("identity", {}).get("worktree") == str(root) and other.get("state") not in {"COMMITTED", "NOOP"}:
                _fail(tx, "another slice still owns this execution worktree")
        tx._atomic_json(path, record)
        tx._atomic_json(_reservation_path(tx, root), _reservation(tx, root, path, record))
        return {"status": "registered", "slice": str(path)}


def _load_slice(tx, args):
    origin, task_path, task, owner = _load_task(tx, args)
    path = _slice_path(task_path, args.slice_id)
    if not tx._safe_private_file(path, tx._transaction_root(tx._common_dir(origin))):
        _fail(tx, "slice is not registered")
    record = tx._load_json(path, "slice registration")
    _validate_record(tx, record)
    if (record["slice_id"] != args.slice_id or record["slice_id"] not in task["allowed_slices"]
            or record["task_sha256"] != tx._digest_bytes(tx._stable_json(task))):
        _fail(tx, "slice record changed")
    root = tx._canonical_repo(record["identity"]["worktree"])
    current = _registered(tx, root, tx._common_dir(origin))
    if (_directory(root) != record["directory"]
            or any(current[k] != record["identity"].get(k) for k in ("repo_root", "worktree", "common_dir", "branch", "ref"))
            or (root == origin and not (record["human_capture"] and task["human_capture_authorized"]))):
        _fail(tx, "execution identity changed")
    _check_paths(tx, root, _scope(tx, record["paths"]), task["scopes"], allow_unmerged=bool(record["merge_parents"]))
    if record["state"] not in {"COMMITTED", "NOOP"}:
        _require_reservation(tx, root, path, record)
    return root, path, record, task, owner


def _reconcile(tx, root, path, record):
    claim = record["claim"]
    head = tx._git_text(root, "rev-parse", "HEAD")
    if head == record["identity"]["head"]:
        return None
    if not claim["attempted"]:
        _fail(tx, "HEAD changed before any owned execution attempt", "history_changed")
    parents = tx._git_text(root, "rev-list", "--parents", "-n", "1", head).split()[1:]
    if (parents != [record["identity"]["head"], *record["merge_parents"]]
            or tx._git_text(root, "rev-parse", "HEAD^{tree}") != claim["candidate"]
            or tx._index_tree(root) != claim["index_after"]
            or _remainder(tx, root, record["paths"]) != claim["remainder"]
            or _preview(tx, root, path.parent, record["paths"]) != claim["candidate"]):
        tx._atomic_json(path, {**record, "state": "REVIEW_REQUIRED"})
        _fail(tx, "committed result or preserved remainder differs; no retry or automatic restoration", "review_required")
    result = {"commit": head, "tree": claim["candidate"], "branch": record["identity"]["branch"]}
    tx._atomic_json(path, {**record, "state": "COMMITTED", "claim": {**claim, "result": result}})
    _release(tx, root, path, record)
    return {"status": "committed", **result}


def merge(tx, args):
    origin = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(origin)):
        root, path, record, task, owner = _load_slice(tx, args)
        if not record["merge_parents"] or record["state"] not in {"REGISTERED", "MERGING"}:
            _fail(tx, "slice has no available merge allowance")
        if tx._git_text(root, "rev-parse", "HEAD") != record["identity"]["head"]:
            _fail(tx, "merge predecessor changed", "history_changed")
        marker = tx._git_state_path(root, "MERGE_HEAD")
        if marker.exists():
            if record["state"] != "MERGING" or marker.read_text().split() != record["merge_parents"]:
                _fail(tx, "unowned or changed merge state")
        else:
            tx._safety_checks(root, allow_default_branch=False)
            if tx._status(root):
                _fail(tx, "start integration from a clean owned candidate")
            tx._atomic_json(path, {**record, "state": "MERGING"})
            tx._run_git(root, ("merge", "--no-commit", "--no-ff", "--no-autostash", "--no-overwrite-ignore",
                              *record["merge_parents"]), check=False)
            if not marker.exists() or marker.read_text().split() != record["merge_parents"]:
                _fail(tx, "merge did not establish its recorded state; inspect before retry", "effect_unknown")
        conflicts = tx._git_text(root, "diff", "--name-only", "--diff-filter=U")
        return {"status": "conflicts" if conflicts else "merged-uncommitted", "worktree": str(root)}


def prepare(tx, args):
    origin = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(origin)):
        root, path, record, task, owner = _load_slice(tx, args)
        if record["state"] == "COMMITTED":
            _release(tx, root, path, record, terminal_retry=True)
            return {"status": "committed", **record["claim"]["result"]}
        if record["state"] == "NOOP":
            _release(tx, root, path, record, terminal_retry=True)
            return {"status": "noop", "tree": record["claim"]["candidate"]}
        if record["state"] == "REVIEW_REQUIRED":
            _fail(tx, "slice is already consumed or requires review")
        if record["claim"] is not None:
            result = _reconcile(tx, root, path, record)
            if result is not None:
                return result
        if tx._git_text(root, "rev-parse", "HEAD") != record["identity"]["head"]:
            _fail(tx, "slice predecessor changed", "history_changed")
        _safety(tx, root, record, resolving=True)
        initial_index = _index_sha(tx, root)
        remainder = _remainder(tx, root, record["paths"])
        candidate = _preview(tx, root, path.parent, record["paths"])
        staged = _preview(tx, root, path.parent, record["paths"], real_index=True)
        if record["merge_parents"] and staged != candidate:
            _fail(tx, "merge index contains changes outside the exact reviewed scope")
        if initial_index != _index_sha(tx, root) or remainder != _remainder(tx, root, record["paths"]):
            _fail(tx, "source changed during preparation", "candidate_changed")
        if record["claim"] is not None and remainder != record["claim"]["remainder"]:
            _fail(tx, "unselected remainder changed; existing slice cannot absorb it")
        token = tx.secrets.token_hex(16)
        claim = {"candidate": candidate, "index_before_sha256": initial_index, "index_after": staged,
                 "remainder": remainder, "token_sha256": tx._digest_text(token), "result": None,
                 "registration_sha256": _registration_sha(tx, record), "attempted": False}
        if not record["merge_parents"] and candidate == tx._git_text(root, "rev-parse", "HEAD^{tree}"):
            if tx._index_tree(root) != staged:
                _fail(tx, "selected staged changes remain; no-op completion would hide them")
            tx._atomic_json(path, {**record, "state": "NOOP", "claim": claim})
            _release(tx, root, path, record)
            return {"status": "noop", "tree": candidate}
        tx._atomic_json(path, {**record, "state": "PREPARED", "claim": claim})
        return {"status": "prepared", "candidate_tree": candidate, "token": token, "slice": str(path)}


def execute(tx, args):
    origin = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(origin)):
        root, path, record, task, owner = _load_slice(tx, args)
        claim = record["claim"]
        if (claim is None or not tx.secrets.compare_digest(claim["token_sha256"], tx._digest_text(args.token))
                or args.reviewed_tree != claim["candidate"]):
            _fail(tx, "slice claim or reviewed tree does not match")
        if record["state"] == "COMMITTED":
            _release(tx, root, path, record, terminal_retry=True)
            return {"status": "committed", **claim["result"]}
        if record["state"] not in {"PREPARED", "STAGED"}:
            _fail(tx, "slice is not executable")
        result = _reconcile(tx, root, path, record)
        if result is not None:
            return result
        if (not _index_matches(tx, root, claim)
                or _remainder(tx, root, record["paths"]) != claim["remainder"]
                or _preview(tx, root, path.parent, record["paths"]) != claim["candidate"]):
            _fail(tx, "scoped candidate or preserved remainder changed", "candidate_changed")
        _safety(tx, root, record, resolving=True)
        conflicts = tx._active_worktree_claims(tx._primary_worktree(root), record["identity"]["ref"])
        if conflicts:
            _fail(tx, "another workflow owns the execution ref")
        _assert_root_unclaimed(tx, root)
        claim = {**claim, "attempted": True}
        record = {**record, "state": "STAGED", "claim": claim}
        tx._atomic_json(path, record)
        _stage_present(tx, root, record["paths"])
        if tx._index_tree(root) != claim["index_after"] or _remainder(tx, root, record["paths"]) != claim["remainder"]:
            _fail(tx, "scoped staging differs from its frozen result", "candidate_changed")
        _safety(tx, root, record)
        command = (("commit", "-m", args.message) if record["merge_parents"] else
                   ("--literal-pathspecs", "commit", "--only", "-m", args.message, "--", *record["paths"]))
        completed = tx._run_git(root, command, check=False)
        result = _reconcile(tx, root, path, record)
        if result is not None:
            return result
        if completed.returncode:
            _fail(tx, "normal-hook scoped commit failed without a commit", "no_commit_failure")
        _fail(tx, "commit result is unknown", "effect_unknown")


def status(tx, args):
    origin = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(origin)):
        origin, path, task, owner = _load_task(tx, args, allow_foreign_owner=True, allow_closed=True)
        rows = []
        for child in sorted(path.with_suffix(".slices").glob("*.json")):
            value = tx._load_json(child, "slice registration")
            _validate_record(tx, value)
            rows.append({"slice": value["slice_id"], "state": value["state"], "worktree": value["identity"]["worktree"]})
        return {"status": owner["state"].lower(), "owner_sha256": tx._digest_bytes(tx._stable_json(owner)), "slices": rows}


def close(tx, args):
    origin = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(origin)):
        origin, path, task, owner = _load_task(tx, args, allow_closed=True)
        for child in path.with_suffix(".slices").glob("*.json"):
            record = tx._load_json(child, "slice registration")
            _validate_record(tx, record)
            if record["state"] not in {"COMMITTED", "NOOP"}:
                _fail(tx, "unfinished slice allowances prevent closure")
            if record["task_sha256"] != tx._digest_bytes(tx._stable_json(task)):
                _fail(tx, "slice belongs to a different task")
            reservation = tx._transaction_root(tx._common_dir(origin)) / "implement-reservations" / (tx._ref_key(record["identity"]["ref"]) + ".json")
            if reservation.exists() or reservation.is_symlink():
                value = tx._load_json(reservation, "Implement reservation")
                if value.get("slice") != str(child):
                    continue  # A later slice may legitimately own the same ref.
                root = tx._canonical_repo(record["identity"]["worktree"])
                _registered(tx, root, tx._common_dir(origin))
                if _directory(root) != record["directory"] or tx._identity(root)["ref"] != record["identity"]["ref"]:
                    _fail(tx, "execution identity changed before closure")
                _release(tx, root, child, record)
        tx._atomic_json(_owner_path(path), {**owner, "state": "CLOSED"})
        return {"status": "closed"}


def add_parsers(subparsers):
    for action in ("begin", "resume", "register", "merge", "prepare", "execute", "status", "close"):
        parser = subparsers.add_parser("implement-" + action)
        parser.add_argument("--origin-root", required=True)
        parser.add_argument("--session-id", required=True)
        if action == "begin":
            parser.add_argument("--intent-sha256", required=True)
            parser.add_argument("--plan-sha256", required=True)
            parser.add_argument("--project-scope", action="append", required=True)
            parser.add_argument("--allow-slice", action="append", required=True)
            parser.add_argument("--allow-human-capture", action="store_true")
        else:
            parser.add_argument("--task", required=True)
        if action == "resume":
            parser.add_argument("--intent-sha256", required=True)
            parser.add_argument("--expected-owner-sha256", required=True)
            parser.add_argument("--quiescence-verified", action="store_true")
        if action in {"register", "merge", "prepare", "execute"}:
            parser.add_argument("--slice-id", required=True)
        if action == "register":
            parser.add_argument("--worktree", required=True)
            parser.add_argument("--expected-head", required=True)
            parser.add_argument("--paths", required=True)
            parser.add_argument("--human-capture", action="store_true")
            parser.add_argument("--merge-parent", action="append")
        if action == "execute":
            parser.add_argument("--token", required=True)
            parser.add_argument("--reviewed-tree", required=True)
            parser.add_argument("--message", required=True)


def validate_cli(tx, args):
    """Live entry is the selected installed owner and current native session."""
    from agent_runtime import installed_skills_dir, native_session_id
    expected = installed_skills_dir() / "commit/scripts/commit_transaction.py"
    actual = Path(tx.__file__).absolute()
    if actual != expected or actual.is_symlink() or not (expected.parent / "implement_local.py").is_file():
        _fail(tx, "use the complete canonical installed commit owner")
    if not native_session_id() or native_session_id() != args.session_id:
        _fail(tx, "Implement CLI session differs from the native caller")
    if tx._canonical_repo(str(Path.cwd())) != tx._canonical_repo(args.origin_root):
        _fail(tx, "Implement CLI cwd differs from the recorded origin checkout")


def dispatch(tx, args):
    action = args.action.removeprefix("implement-")
    return {"begin": begin, "resume": resume, "register": register, "merge": merge, "prepare": prepare,
            "execute": execute, "status": status, "close": close}[action](tx, args)
