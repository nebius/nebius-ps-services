"""Receipt-bound local slice commits for native Implement worktrees.

Private adapter of commit_transaction, never a standalone authorization entry.
Milestone delivery and scoped retirement use the private sibling module.
"""
from __future__ import annotations

import functools
import hashlib
import importlib.util
import os
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile

_merge_spec = importlib.util.spec_from_file_location(
    "commit_implement_merge", Path(__file__).with_name("implement_merge.py")
)
assert _merge_spec is not None and _merge_spec.loader is not None
implement_merge = importlib.util.module_from_spec(_merge_spec)
_merge_spec.loader.exec_module(implement_merge)


_milestone_spec = importlib.util.spec_from_file_location(
    "commit_implement_milestone", Path(__file__).with_name("implement_milestone.py")
)
assert _milestone_spec is not None and _milestone_spec.loader is not None
milestone = importlib.util.module_from_spec(_milestone_spec)
_milestone_spec.loader.exec_module(milestone)

TASK = "commit-transaction.implement-task.v1"
ALLOCATION = "commit-transaction.implement-allocation.v1"
SLICE = "commit-transaction.implement-slice.v1"
OWNER = "commit-transaction.implement-owner.v1"
ALLOCATION_OWNER = "commit-transaction.implement-allocation-owner.v1"
RESERVATION = "commit-transaction.implement-reservation.v1"
MAX_PATH_BYTES = 96 * 1024
MAX_DISCOVERY_ENTRIES = 4096
ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,95}\Z")
ALLOCATION_SCRATCH = re.compile(r"\.(task(?:\.owner)?\.json)\.[a-z0-9_]{8}\.tmp\Z")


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


@functools.cache
def _darwin_lib():
    import ctypes

    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    lib.fgetattrlist.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                ctypes.c_size_t, ctypes.c_ulong)
    return lib


def _volume_uuid(fd):
    """Read ATTR_VOL_UUID from the open directory, checking returned attributes."""
    import ctypes

    returned, volume_info, volume_uuid = 0x80000000, 0x80000000, 0x00040000
    request = struct.pack("=HH5I", 5, 0, returned, volume_info | volume_uuid, 0, 0, 0)
    result = ctypes.create_string_buffer(40)
    if (_darwin_lib().fgetattrlist(fd, request, result, len(result), 0) != 0
            or struct.unpack_from("=6I", result) != (40, returned, volume_uuid, 0, 0, 0)
            or result.raw[24:] == bytes(16)):
        raise ValueError("directory volume UUID unavailable")
    return result.raw[24:].hex()


@functools.cache
def _boot_time():
    import ctypes

    # Darwin LP64 timeval. Use whole seconds so an uncertain boundary refuses.
    value = ctypes.c_long * 2
    boot = value()
    size = ctypes.c_size_t(ctypes.sizeof(boot))
    if (_darwin_lib().sysctlbyname(b"kern.boottime", boot, ctypes.byref(size), None, 0)
            or size.value != ctypes.sizeof(boot) or boot[0] <= 0):
        raise ValueError("boot time unavailable")
    return boot[0]


def _directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or path.is_symlink() or path.resolve() != path:
        raise ValueError("worktree directory is redirected")
    if sys.platform != "darwin":
        return [info.st_dev, info.st_ino]
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        volume = _volume_uuid(fd)
        pinned = os.fstat(fd)
        if (not os.path.samestat(info, pinned) or not os.path.samestat(pinned, path.lstat())
                or path.resolve() != path or pinned.st_birthtime <= 0):
            raise ValueError("directory changed during volume observation")
        return {"volume_uuid": volume, "inode": pinned.st_ino,
                "birth_us": int(pinned.st_birthtime * 1_000_000)}
    finally:
        os.close(fd)


def _valid_directory(value):
    if isinstance(value, list):
        return len(value) == 2 and all(type(v) is int and v >= 0 for v in value)
    return (isinstance(value, dict) and set(value) == {"volume_uuid", "inode", "birth_us"}
            and isinstance(value["volume_uuid"], str)
            and re.fullmatch("[0-9a-f]{32}", value["volume_uuid"]) is not None
            and value["volume_uuid"] != "0" * 32
            and all(type(value[k]) is int and value[k] > 0 for k in ("inode", "birth_us")))


def _data_volume():
    root = Path("/System/Volumes/Data")
    return root.stat().st_dev, _directory(root)["volume_uuid"]


def _matches_directory(root, expected, task_path, common):
    """Never rewrite an issued grant or re-key a registered slice on resume."""
    if not _valid_directory(expected):
        return False
    current = _directory(root)
    if isinstance(expected, dict) or isinstance(current, list):
        return current == expected
    # An outstanding numeric Darwin grant predates UUID capture. Only an in-place
    # boot on the same local Data volume can explain a changed device number.
    previous_device, inode = expected
    info = root.lstat()
    if inode != current["inode"] or inode != info.st_ino:
        return False
    if info.st_dev == previous_device:
        return True
    if sys.platform != "darwin" or not 0 < previous_device <= 0xffffffff:
        return False
    boot = _boot_time()
    grant = task_path.lstat()
    git = root / ".git"
    entry = git.lstat()
    database = common.lstat()
    device, volume = _data_volume()
    return (stat.S_ISREG(grant.st_mode) and grant.st_nlink == 1
            and grant.st_uid == os.getuid() and not grant.st_mode & 0o077
            and task_path.resolve() == task_path and git.resolve() == git
            and info.st_dev == grant.st_dev == entry.st_dev == database.st_dev == device
            and current["volume_uuid"] == volume == _directory(task_path.parent)["volume_uuid"]
            and _directory(common)["volume_uuid"] == volume
            and 0 < database.st_birthtime <= grant.st_ctime
            and 0 < grant.st_birthtime <= grant.st_ctime < boot
            and 0 < info.st_birthtime < boot and 0 < entry.st_birthtime < boot
            and _directory(root) == current and os.path.samestat(grant, task_path.lstat()))


def _receipt(tx, root, session, digest, *, allow_descendant_head=False):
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
    if allow_descendant_head:
        previous = receipt.get("base_head")
        if (not tx._valid_object(previous)
                or tx._run_git(root, ("--no-replace-objects", "merge-base", "--is-ancestor", previous, identity["head"]),
                               check=False).returncode != 0):
            _fail(tx, "root receipt history no longer precedes the human checkout")
        expected["base_head"] = previous
    if (set(receipt) != {*expected, "turn_sha256", "prompt_sha256"}
            or any(receipt.get(k) != v for k, v in expected.items())
            or any(not tx._valid_digest(receipt.get(k)) for k in ("turn_sha256", "prompt_sha256"))
            or tx._digest_bytes(tx._stable_json(receipt)) != digest):
        _fail(tx, "root receipt does not match Implement intake")
    return receipt, identity


def _owner_path(task_path):
    return task_path.with_suffix(".owner.json")


def _allocation_path(task_path, plan_sha256):
    return task_path.with_suffix(".allocations") / plan_sha256 / "task.json"


def _contained(tx, scopes, parent_scopes):
    if any(not any(item == prefix or item.startswith(prefix + "/") for prefix in parent_scopes)
           for item in scopes):
        _fail(tx, "allocation scope exceeds the original task scope")


def _task_record(tx, origin, path, *, root_only=False):
    private = tx._transaction_root(tx._common_dir(origin))
    if not tx._safe_private_file(path, private):
        _fail(tx, "Implement task is unavailable or unsafe")
    task = tx._load_json(path, "Implement task")
    return _task_value(tx, origin, path, task, root_only=root_only)


def _task_value(tx, origin, path, task, *, root_only=False, staged_path=None):
    """Validate published or staged bytes against their canonical task path."""
    common = tx._common_dir(origin)
    private = tx._transaction_root(common)
    keys = {"schema", "origin", "origin_directory", "origin_session_sha256", "receipt_sha256",
            "plan_sha256", "scopes", "allowed_slices", "human_capture_authorized"}
    allocation = task.get("schema") == ALLOCATION
    if not allocation and "objective_contract_sha256" in task:
        if not tx._valid_digest(task["objective_contract_sha256"]):
            _fail(tx, "invalid objective scope binding")
        keys.add("objective_contract_sha256")
    if allocation:
        keys |= {"parent_task", "parent_task_sha256", "parent_owner_sha256", "receipt_base_head"}
    if (set(task) != keys or task["schema"] not in {TASK, ALLOCATION}
            or (root_only and allocation)
            or not isinstance(task["origin"], dict)
            or task["origin"].get("common_dir") != str(common)
            or not isinstance(task["origin"].get("worktree"), str) or not _valid_directory(task["origin_directory"])
            or not tx._valid_digest(task["origin_session_sha256"])
            or not tx._valid_digest(task["receipt_sha256"])
            or not tx._valid_digest(task["plan_sha256"])
            or type(task["human_capture_authorized"]) is not bool):
        _fail(tx, "Implement task identity changed")
    bound_root, bound_identity = milestone.bound_directory(tx, path, task)
    if bound_root != str(origin) or not _matches_directory(origin, bound_identity, staged_path or path, common):
        _fail(tx, "Implement task checkout identity changed")
    _scope(tx, task["scopes"])
    _slice_ids(tx, task["allowed_slices"])
    if allocation:
        if (not isinstance(task["parent_task"], str)
                or not tx._valid_digest(task["parent_task_sha256"])
                or not tx._valid_digest(task["parent_owner_sha256"])
                or not tx._valid_object(task["receipt_base_head"])
                or task["human_capture_authorized"]):
            _fail(tx, "Implement allocation identity changed")
        parent_path = Path(task["parent_task"])
        parent = _task_record(tx, origin, parent_path, root_only=True)
        if (path != _allocation_path(parent_path, task["plan_sha256"])
                or tx._digest_bytes(tx._stable_json(parent)) != task["parent_task_sha256"]
                or task["plan_sha256"] == parent["plan_sha256"]
                or set(task["allowed_slices"]) & set(parent["allowed_slices"])):
            _fail(tx, "Implement allocation parent changed")
        _contained(tx, task["scopes"], parent["scopes"])
    elif path != private / "implement" / task["origin_session_sha256"] / (task["receipt_sha256"] + ".json"):
        _fail(tx, "Implement task identity changed")
    return task


def _owner_record(tx, origin, path, task):
    private = tx._transaction_root(tx._common_dir(origin))
    owner_path = _owner_path(path)
    if not tx._safe_private_file(owner_path, private):
        _fail(tx, "Implement owner record is unavailable")
    owner = tx._load_json(owner_path, "Implement owner")
    allocation = task["schema"] == ALLOCATION
    keys = {"schema", "task_sha256", "session_sha256", "receipt_sha256", "state", "predecessor_sha256"}
    if allocation:
        keys.add("parent_owner_sha256")
    if (set(owner) != keys
            or owner["schema"] != (ALLOCATION_OWNER if allocation else OWNER)
            or owner["task_sha256"] != tx._digest_bytes(tx._stable_json(task))
            or owner["state"] not in {"ACTIVE", "CLOSED"}
            or not tx._valid_digest(owner["session_sha256"])
            or not tx._valid_digest(owner["receipt_sha256"])
            or (owner["predecessor_sha256"] is not None and not tx._valid_digest(owner["predecessor_sha256"]))
            or (allocation and not tx._valid_digest(owner["parent_owner_sha256"]))):
        _fail(tx, "Implement owner record changed")
    return owner


def _parent_owner(tx, origin, task):
    parent_path = Path(task["parent_task"])
    parent = _task_record(tx, origin, parent_path, root_only=True)
    return _owner_record(tx, origin, parent_path, parent)


def _load_task(tx, arguments, *, allow_foreign_owner=False, allow_closed=False):
    origin = tx._canonical_repo(arguments.origin_root)
    path = Path(arguments.task)
    task = _task_record(tx, origin, path)
    owner = _owner_record(tx, origin, path, task)
    if arguments.action.removeprefix("implement-") not in {"status", *milestone.ACTIONS}:
        milestone.require_open(tx, Path(task.get("parent_task", path)))
    if owner["state"] != "ACTIVE" and not allow_closed:
        _fail(tx, "Implement task is closed", "task_closed")
    if not allow_foreign_owner and owner["session_sha256"] != tx._digest_text(arguments.session_id):
        _fail(tx, "resume the task with current root intent before taking ownership")
    if task["schema"] == ALLOCATION:
        parent_owner = _parent_owner(tx, origin, task)
        if owner["state"] == "ACTIVE":
            if parent_owner["state"] != "ACTIVE":
                _fail(tx, "Implement allocation parent is closed", "task_closed")
            if (not allow_foreign_owner and (
                    owner["parent_owner_sha256"] != tx._digest_bytes(tx._stable_json(parent_owner))
                    or any(owner[k] != parent_owner[k] for k in ("session_sha256", "receipt_sha256")))):
                _fail(tx, "resume the allocation with the current parent owner")
    return origin, path, task, owner


def _allocation_directory(tx, path, *, create=False):
    if path.exists() or path.is_symlink():
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or path.resolve() != path):
            _fail(tx, "allocation directory is unsafe")
    tx._secure_directory(path, create=create)


def _allocation_entries(tx, task_path):
    directory = task_path.with_suffix(".allocations")
    if not directory.exists() and not directory.is_symlink():
        return []
    _allocation_directory(tx, directory)
    entries = list(directory.iterdir())
    if len(entries) > 4096:
        _fail(tx, "allocation family exceeds the finite record bound")
    for entry in entries:
        _allocation_directory(tx, entry)
        identity = entry.name.removeprefix(".pending-")
        if not tx._valid_digest(identity):
            _fail(tx, "allocation family contains an unknown record")
    return sorted(entries)


def _allocations(tx, origin, task_path, *, pending_path=None):
    """Read the bounded append-only family while holding the repository lock."""
    paths = []
    for entry in _allocation_entries(tx, task_path):
        if entry.name.startswith(".pending-"):
            if pending_path is None or entry != pending_path:
                _fail(tx, "unfinished allocation publication must be reconciled first")
            continue
        paths.append(entry / "task.json")
    result = []
    for path in sorted(paths):
        task = _task_record(tx, origin, path)
        if task["schema"] != ALLOCATION or task["parent_task"] != str(task_path):
            _fail(tx, "allocation family parent changed")
        owner = _owner_record(tx, origin, path, task)
        result.append((path, task, owner))
    return result


def _initial_allocation_owner(tx, task):
    return {"schema": ALLOCATION_OWNER, "task_sha256": tx._digest_bytes(tx._stable_json(task)),
            "session_sha256": task["origin_session_sha256"], "receipt_sha256": task["receipt_sha256"],
            "state": "ACTIVE", "predecessor_sha256": None,
            "parent_owner_sha256": task["parent_owner_sha256"]}


def _pending_records(tx, origin, pending):
    """Atomic scratch is never authority; accept only the writer's exact shape."""
    private = tx._transaction_root(tx._common_dir(origin))
    entries = list(pending.iterdir())
    if len(entries) > 3:
        _fail(tx, "pending allocation contains unexpected records")
    records, scratch = {}, {}
    for entry in entries:
        if not tx._safe_private_file(entry, private):
            _fail(tx, "pending allocation is unsafe")
        if entry.name in {"task.json", "task.owner.json"}:
            records[entry.name] = tx._load_json(entry, "pending allocation")
        else:
            match = ALLOCATION_SCRATCH.fullmatch(entry.name)
            if not match or match[1] in scratch or entry.stat().st_size > tx.MAX_JSON_BYTES:
                _fail(tx, "pending allocation contains an unknown record")
            scratch[match[1]] = entry
    if (set(records) & set(scratch)
            or ("task.json" not in records and ("task.owner.json" in records or "task.owner.json" in scratch))):
        _fail(tx, "pending allocation records are contradictory")
    return records, list(scratch.values())


def _publish_allocation(tx, origin, path, pending, task, owner):
    """Publish both records together; published missing owners never regenerate."""
    expected = {"task.json": task, "task.owner.json": owner}
    if any(len(tx._stable_json(value)) > tx.MAX_JSON_BYTES for value in expected.values()):
        _fail(tx, "allocation exceeds the existing private record size bound")
    _allocation_directory(tx, path.parent.parent, create=True)
    _allocation_directory(tx, pending, create=True)
    records, scratch = _pending_records(tx, origin, pending)
    if any(value != expected[name] for name, value in records.items()):
        _fail(tx, "pending allocation cannot change")
    # All publishers hold the same repository lock. A retry cannot overlap the
    # writer that left this unpublished scratch; resume also verifies quiescence.
    for temporary in scratch:
        temporary.unlink()
    for name, value in expected.items():
        record = pending / name
        if name not in records:
            tx._atomic_json(record, value)
        descriptor = os.open(record, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    tx._fsync_directory(pending)
    os.rename(pending, path.parent)
    tx._fsync_directory(path.parent.parent)


def _allocation_origin(tx, origin, current, record):
    """Keep an existing allocation's snapshot across unrelated human commits."""
    previous = record.get("origin")
    if (not isinstance(previous, dict) or set(previous) != set(current)
            or any(previous[k] != value for k, value in current.items() if k != "head")
            or not tx._valid_object(previous.get("head"))
            or tx._run_git(origin, ("merge-base", "--is-ancestor", previous["head"], current["head"]),
                           check=False).returncode != 0):
        _fail(tx, "allocation origin no longer precedes the human checkout")
    return previous


def _resume_allocations(tx, origin, parent_path, parent, parent_owner):
    """Reconcile unpublished work after receipt, old-owner CAS and quiescence."""
    entries = _allocation_entries(tx, parent_path)
    pending_paths = [entry for entry in entries if entry.name.startswith(".pending-")]
    if len(pending_paths) > 1:
        _fail(tx, "multiple pending allocations require owner review")
    pending = pending_paths[0] if pending_paths else None
    family = _allocations(tx, origin, parent_path, pending_path=pending)
    allocated = [*parent["allowed_slices"], *(unit for _, task, _ in family for unit in task["allowed_slices"])]
    _slice_ids(tx, sorted(allocated))
    if pending is not None:
        target = _allocation_path(parent_path, pending.name.removeprefix(".pending-"))
        if target.parent.exists():
            _fail(tx, "published allocation has contradictory pending state")
        records, scratch = _pending_records(tx, origin, pending)
        task = records.get("task.json")
        if task is not None:
            _task_value(tx, origin, target, task, staged_path=pending / "task.json")
            owner_sha = tx._digest_bytes(tx._stable_json(parent_owner))
            if (task["schema"] != ALLOCATION or task["parent_task"] != str(parent_path)
                    or task["parent_owner_sha256"] != owner_sha
                    or task["origin_session_sha256"] != parent_owner["session_sha256"]
                    or task["receipt_sha256"] != parent_owner["receipt_sha256"]):
                _fail(tx, "pending allocation differs from its original parent owner")
            _allocation_origin(tx, origin, tx._identity(origin), task)
            if tx._run_git(origin, ("merge-base", "--is-ancestor", task["receipt_base_head"], task["origin"]["head"]),
                           check=False).returncode != 0:
                _fail(tx, "pending allocation receipt history changed")
            _slice_ids(tx, sorted([*allocated, *task["allowed_slices"]]))
            initial_owner = _initial_allocation_owner(tx, task)
            if records.get("task.owner.json", initial_owner) != initial_owner:
                _fail(tx, "pending allocation owner is not its original unpublished owner")
            _publish_allocation(tx, origin, target, pending, task, initial_owner)
        else:
            # No durable request exists. Discard only proven writer scratch;
            # neither a partial file nor its directory name can create a grant.
            for temporary in scratch:
                temporary.unlink()
            pending.rmdir()
    directory = parent_path.with_suffix(".allocations")
    if directory.exists():
        # Also finish an uncertain prior rename before transferring ownership.
        tx._fsync_directory(directory)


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
            or not _valid_directory(record["directory"])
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
    return _ref_reservation_path(tx, tx._common_dir(root), tx._identity(root)["ref"])


def _ref_reservation_path(tx, common, ref):
    return tx._transaction_root(common) / "implement-reservations" / (tx._ref_key(ref) + ".json")


def assert_unreserved(tx, root):
    assert_ref_unreserved(tx, tx._common_dir(root), tx._identity(root)["ref"])


def assert_ref_unreserved(tx, common, ref):
    path = _ref_reservation_path(tx, common, ref)
    if path.exists() or path.is_symlink():
        _fail(tx, "an Implement slice owns this ref; finish its exact transaction first")


def retained_checkout(tx, root, *, switching=False, exclude_task=None, prospective_ref=None):
    """Identify a registered execution checkout, including gaps between slice commits."""
    common = tx._common_dir(root)
    private = tx._transaction_root(common)
    directory = private / "implement"
    if not os.path.lexists(directory):
        return None
    reference = tx._run_git(root, ("symbolic-ref", "--quiet", "HEAD"), check=False)
    if reference.returncode not in (0, 1):
        _fail(tx, "cannot observe retained checkout branch")
    ref = reference.stdout.decode().strip() if reference.returncode == 0 else None
    remaining = MAX_DISCOVERY_ENTRIES

    def entries(folder):
        nonlocal remaining
        _allocation_directory(tx, folder)
        with os.scandir(folder) as stream:
            for item in stream:
                remaining -= 1
                if remaining < 0:
                    _fail(tx, "Implement checkout inspection exceeds the record limit")
                yield Path(item.path)

    def read(path):
        if not tx._safe_private_file(path, private):
            _fail(tx, "Implement checkout registration is unsafe")
        return tx._load_json(path, "Implement checkout registration")

    def matches(path, branch, directory, retired):
        if str(root) != path and ref != branch and prospective_ref != branch:
            return False
        return not any(
            lane["path"] == path and lane["ref"] == branch and lane["directory"] == directory
            for lane in retired
        )

    def registered_slices(task_path, origin, retired):
        slices = task_path.with_suffix(".slices")
        if not os.path.lexists(slices):
            return False
        for path in entries(slices):
            if path.suffix != ".json":
                continue
            value = read(path)
            _validate_record(tx, value)
            identity = value["identity"]
            if (identity["common_dir"] == str(common)
                    and not value["human_capture"] and identity["worktree"] != origin
                    and matches(identity["worktree"], identity["ref"], value["directory"], retired)):
                return True
        return False

    for session in entries(directory):
        if not tx._valid_digest(session.name):
            _fail(tx, "Unrecognized Implement session record")
        for path in entries(session):
            if not tx._valid_digest(path.stem) or path.suffix != ".json":
                continue
            task = read(path)
            identity = task.get("origin")
            if (
                task.get("schema") != TASK
                or not isinstance(identity, dict)
                or identity.get("common_dir") != str(common)
                or not isinstance(identity.get("worktree"), str)
            ):
                _fail(tx, "Invalid Implement checkout task")
            owner = _owner_record(tx, root, path, task)
            if owner["state"] == "CLOSED":
                continue
            origin, _ = milestone.bound_directory(tx, path, task)
            if switching and path != exclude_task:
                binding = milestone.relocation_binding(tx, path, task)
                if str(root) == origin or (milestone.relocation_pending(binding)
                                           and str(root) in {binding["target"], binding["source"]}):
                    return "Implement delivery checkout"
                recovery = milestone.branch_recovery(tx, path)
                if recovery and recovery["phase"] == "prepared" and str(root) == recovery["plan"]["copy"]:
                    return "Implement preservation checkout"
                if prospective_ref and prospective_ref == milestone.recorded_destination(
                        tx, path, task, owner, milestone.load(tx, path))["ref"]:
                    return "Implement delivery branch"
            journal = milestone.load(tx, path)
            retired = [
                lane for lane in journal["delivery"]["trees"]
                if journal.get("retirement", {}).get(lane["ref"]) == "done"
            ] if journal else []
            binding = path.with_suffix(".baseline.json")
            if os.path.lexists(binding):
                value = read(binding)
                if value.get("task") != owner["task_sha256"]:
                    _fail(tx, "Implement baseline owner identity changed")
                if matches(value["path"], value["ref"], value["directory"], retired):
                    return "Implement baseline"
            if registered_slices(path, origin, retired):
                return "Implement execution checkout"
            for allocation in _allocation_entries(tx, path):
                if registered_slices(allocation / "task.json", origin, retired):
                    return "Implement allocation checkout"
    return None


def _assert_root_unclaimed(tx, root):
    _assert_claim_inactive(tx, root, tx.expected_claim_path(root))


def _assert_claim_inactive(tx, root, path):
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


def _worktree_registration(tx, root):
    records = tx._run_git(root, ("worktree", "list", "--porcelain", "-z")).stdout.split(b"\0\0")
    matches = []
    for record in records:
        row = dict(line.partition(b" ")[::2] for line in record.split(b"\0") if line)
        if row.get(b"worktree") == os.fsencode(root):
            matches.append(row)
    if len(matches) != 1 or b"prunable" in matches[0]:
        _fail(tx, "native worktree registration changed")
    return matches[0]


def _registered(tx, root, common):
    if tx._common_dir(root) != common:
        _fail(tx, "execution worktree belongs to another repository")
    row = _worktree_registration(tx, root)
    identity = tx._identity(root)
    if row.get(b"branch") != identity["ref"].encode() or row.get(b"HEAD") != identity["head"].encode():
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
        _hash_working_file(tx, root, name, digest)
    return {"index": tx._digest_bytes(b"\0".join(index)), "source": digest.hexdigest()}


def _hash_working_file(tx, root, name, digest):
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
        return
    digest.update(str(stat.S_IMODE(before.st_mode)).encode() + b"\0")
    if stat.S_ISLNK(before.st_mode):
        digest.update(b"link\0" + os.fsencode(os.readlink(path)) + b"\0")
        return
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
        if args.objective_contract_sha256 is not None:
            if not tx._valid_digest(args.objective_contract_sha256):
                _fail(tx, "invalid objective scope binding")
            task["objective_contract_sha256"] = args.objective_contract_sha256
        if path.exists():
            existing = _task_record(tx, root, path, root_only=True)
            task["origin_directory"] = existing["origin_directory"]
            if existing != task:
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
        takeover = owner["session_sha256"] != tx._digest_text(args.session_id)
        _, current = _receipt(tx, origin, args.session_id, args.intent_sha256, allow_descendant_head=takeover)
        if (current["ref"] != args.expected_origin_ref or not tx._valid_object(args.expected_origin_head)
                or tx._run_git(origin, ("--no-replace-objects", "merge-base", "--is-ancestor",
                                        args.expected_origin_head, current["head"]), check=False).returncode != 0):
            _fail(tx, "human checkout no longer follows the released checkpoint branch and history")
        if not args.quiescence_verified:
            _fail(tx, "prior owner and jobs must be reconciled before transfer")
        if tx._digest_bytes(tx._stable_json(owner)) != args.expected_owner_sha256:
            _fail(tx, "task owner changed")
        if task["schema"] == ALLOCATION:
            parent_owner = _parent_owner(tx, origin, task)
            if (parent_owner["state"] != "ACTIVE"
                    or parent_owner["session_sha256"] != tx._digest_text(args.session_id)
                    or parent_owner["receipt_sha256"] != args.intent_sha256):
                _fail(tx, "resume the parent with the same current root intent first")
        else:
            _resume_allocations(tx, origin, task_path, task, owner)
        updated = {**owner, "session_sha256": tx._digest_text(args.session_id),
                   "receipt_sha256": args.intent_sha256, "predecessor_sha256": args.expected_owner_sha256}
        if task["schema"] == ALLOCATION:
            updated["parent_owner_sha256"] = tx._digest_bytes(tx._stable_json(parent_owner))
        if (tx._identity(origin) != current
                or not _matches_directory(origin, milestone.bound_directory(tx, task_path, task)[1],
                                          task_path, Path(current["common_dir"]))):
            _fail(tx, "human checkout changed during transfer")
        tx._atomic_json(_owner_path(task_path), updated)
        return {"status": "active", "owner_sha256": tx._digest_bytes(tx._stable_json(updated))}


def allocate(tx, args):
    """Append one finite, contained plan without changing its parent allowance."""
    root = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(root)):
        origin, parent_path, parent, parent_owner = _load_task(tx, args)
        if parent["schema"] != TASK:
            _fail(tx, "nested continuation allocations are forbidden")
        parent_sha = tx._digest_bytes(tx._stable_json(parent))
        owner_sha = tx._digest_bytes(tx._stable_json(parent_owner))
        if parent_sha != args.expected_task_sha256:
            _fail(tx, "allocation parent task changed")
        if owner_sha != args.expected_owner_sha256:
            _fail(tx, "task owner changed")
        receipt, identity = _receipt(tx, origin, args.session_id, args.intent_sha256,
                                     allow_descendant_head=True)
        if parent_owner["receipt_sha256"] != args.intent_sha256:
            _fail(tx, "resume the parent with current root intent before allocating")
        if not tx._valid_digest(args.plan_sha256) or args.plan_sha256 == parent["plan_sha256"]:
            _fail(tx, "continuation requires a distinct accepted plan digest")
        scopes = _scope(tx, sorted(args.project_scope))
        _contained(tx, scopes, parent["scopes"])
        allowed = _slice_ids(tx, sorted(args.allow_slice))
        path = _allocation_path(parent_path, args.plan_sha256)
        pending = path.parent.with_name(".pending-" + args.plan_sha256)
        family = _allocations(tx, origin, parent_path, pending_path=pending)
        directory = _directory(origin)
        for sibling, record, _ in family:
            if sibling == path:
                identity = _allocation_origin(tx, origin, identity, record)
                directory = record["origin_directory"]
        pending_task = pending / "task.json"
        if pending_task.exists() or pending_task.is_symlink():
            if not tx._safe_private_file(pending_task, tx._transaction_root(tx._common_dir(origin))):
                _fail(tx, "pending allocation is unsafe")
            staged = _task_value(tx, origin, path, tx._load_json(pending_task, "pending allocation"),
                                 staged_path=pending_task)
            identity = _allocation_origin(tx, origin, identity, staged)
            directory = staged["origin_directory"]
        task = {"schema": ALLOCATION, "origin": identity, "origin_directory": directory,
                "origin_session_sha256": tx._digest_text(args.session_id),
                "receipt_sha256": args.intent_sha256, "plan_sha256": args.plan_sha256,
                "scopes": scopes, "allowed_slices": allowed, "human_capture_authorized": False,
                "parent_task": str(parent_path), "parent_task_sha256": parent_sha,
                "parent_owner_sha256": owner_sha, "receipt_base_head": receipt["base_head"]}
        allocated = list(parent["allowed_slices"])
        existing_owner = None
        for sibling, record, owner in family:
            if sibling == path:
                if record != task:
                    _fail(tx, "continuation allocation cannot change")
                existing_owner = owner
            else:
                allocated.extend(record["allowed_slices"])
        if set(allowed) & set(allocated):
            _fail(tx, "continuation slice identifier is already allocated")
        # Reuse the existing finite serialization bound for the entire family.
        _slice_ids(tx, sorted([*allocated, *allowed]))
        if existing_owner is None:
            existing_owner = _initial_allocation_owner(tx, task)
            _publish_allocation(tx, origin, path, pending, task, existing_owner)
        elif pending.exists() or pending.is_symlink():
            _fail(tx, "published allocation has contradictory pending state")
        # A prior rename may have completed before its directory fsync failed.
        tx._fsync_directory(path.parent)
        tx._fsync_directory(path.parent.parent)
        # Exact replay never recreates or reopens a consumed child's owner.
        return {"status": existing_owner["state"].lower(), "task": str(path),
                "task_sha256": tx._digest_bytes(tx._stable_json(task)), "parent_task_sha256": parent_sha}


def _validate_path_revision(tx, journal, expected):
    if (not isinstance(journal, dict) or set(journal) != {"schema", "before", "after"}
            or journal["schema"] != "commit/implement-path-revision-v1"):
        _fail(tx, "path revision journal is invalid")
    before, after = journal["before"], journal["after"]
    for record in (before, after):
        _validate_record(tx, record)
        if record["state"] != "REGISTERED" or record["claim"] is not None:
            _fail(tx, "only an unprepared registration may extend paths")
    if (_registration_sha(tx, before) != expected
            or not set(before["paths"]) < set(after["paths"])
            or any(before[k] != after[k] for k in before if k != "paths")):
        _fail(tx, "path revision must preserve the registration and only add files")
    return before, after


def _require_no_pending_path_revision(tx, path, record, *, replaying=None):
    directory = path.with_suffix(".path-revisions")
    if not directory.exists() and not directory.is_symlink():
        return
    tx._secure_directory(directory, create=False)
    for journal_path in directory.glob("*.json"):
        expected = journal_path.stem
        if (not tx._valid_digest(expected)
                or not tx._safe_private_file(journal_path, directory)):
            _fail(tx, "path revision journal is unsafe")
        journal = tx._load_json(journal_path, "path revision")
        before, _ = _validate_path_revision(tx, journal, expected)
        if expected != replaying and _registration_sha(tx, record) == _registration_sha(tx, before):
            _fail(tx, "path revision is pending; replay its exact registration correction")


def _extend_registration(tx, root, path, existing, requested, expected):
    implement_merge.require_unplanned(tx, path)
    if not tx._valid_digest(expected):
        _fail(tx, "expected registration digest is invalid")
    directory = path.with_suffix(".path-revisions")
    journal_path = directory / (expected + ".json")
    journal = {"schema": "commit/implement-path-revision-v1", "before": existing, "after": requested}
    if journal_path.exists() or journal_path.is_symlink():
        if not tx._safe_private_file(journal_path, directory):
            _fail(tx, "path revision journal is unsafe")
        journal = tx._load_json(journal_path, "path revision")
    before, after = _validate_path_revision(tx, journal, expected)
    if after != requested or existing not in (before, after):
        _fail(tx, "path revision replay changed or registration is no longer unprepared")
    _require_no_pending_path_revision(tx, path, existing, replaying=expected)
    _assert_root_unclaimed(tx, root)
    reservation = _reservation_path(tx, root)
    if not tx._safe_private_file(reservation, tx._transaction_root(tx._common_dir(root))):
        _fail(tx, "Implement execution reservation changed")
    observed = tx._load_json(reservation, "Implement reservation")
    old_reservation, new_reservation = (_reservation(tx, root, path, value) for value in (before, after))
    if (observed not in (old_reservation, new_reservation)
            or (existing == after and observed != new_reservation)
            or (not journal_path.exists() and observed != old_reservation)):
        _fail(tx, "path revision reservation is missing, foreign or reversed")
    # A durable before/after journal fences prepare even at the old/old boundary.
    # Exact replay alone completes old/old, old/new or new/new publication.
    tx._secure_directory(directory, create=True)
    tx._atomic_json(journal_path, journal)
    tx._atomic_json(reservation, new_reservation)
    tx._atomic_json(path, after)
    return {"status": "registered", "slice": str(path)}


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
            if not _matches_directory(root, existing["directory"], task_path, Path(identity["common_dir"])):
                _fail(tx, "execution identity changed")
            record["directory"] = existing["directory"]
            if args.expected_registration_sha256 is not None:
                return _extend_registration(tx, root, path, existing, record,
                                            args.expected_registration_sha256)
            _require_no_pending_path_revision(tx, path, existing)
            if any(existing.get(k) != v for k, v in record.items() if k not in {"state", "claim"}):
                _fail(tx, "slice registration cannot change")
            if existing["state"] not in {"COMMITTED", "NOOP"}:
                reservation = _reservation_path(tx, root)
                if not reservation.exists():
                    _assert_root_unclaimed(tx, root)
                    tx._atomic_json(reservation, _reservation(tx, root, path, existing))
                _require_reservation(tx, root, path, existing)
            return {"status": existing["state"].lower(), "slice": str(path)}
        if args.expected_registration_sha256 is not None:
            _fail(tx, "path extension requires an existing registration")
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
    _require_no_pending_path_revision(tx, path, record)
    if (record["slice_id"] != args.slice_id or record["slice_id"] not in task["allowed_slices"]
            or record["task_sha256"] != tx._digest_bytes(tx._stable_json(task))):
        _fail(tx, "slice record changed")
    root = tx._canonical_repo(record["identity"]["worktree"])
    current = _registered(tx, root, tx._common_dir(origin))
    if (not _matches_directory(root, record["directory"], task_path, Path(current["common_dir"]))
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
        return implement_merge.merge(tx, root, path, record, task)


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
        if record["merge_parents"]:
            implement_merge.require_complete(tx, root, path, record)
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
        if record["merge_parents"]:
            implement_merge.require_complete(tx, root, path, record)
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


def discover(tx, args):
    """Observe parent tasks; synchronization is not task or transfer authority."""
    origin = tx._canonical_repo(args.origin_root)
    try:
        scope = args.project_scope if args.project_scope == "." else _path(args.project_scope)
    except ValueError as exc:
        _fail(tx, str(exc))
    common = tx._common_dir(origin)
    directory = tx._transaction_root(common) / "implement"
    result = {"status": "none", "origin_root": str(origin), "common_dir": str(common),
              "project_scope": scope, "tasks": []}
    if not directory.exists() and not directory.is_symlink():
        return result  # An empty observation must not create a private store.
    remaining = MAX_DISCOVERY_ENTRIES

    def entries(path):
        nonlocal remaining
        _allocation_directory(tx, path)
        rows = []
        with os.scandir(path) as stream:
            for entry in stream:
                remaining -= 1
                if remaining < 0:
                    _fail(tx, "Implement discovery exceeds the finite record bound")
                rows.append(Path(entry.path))
        return sorted(rows)

    with tx._repository_lock(common):
        for session_dir in entries(directory):
            if not tx._valid_digest(session_dir.name):
                _fail(tx, "Implement discovery contains an unknown session entry")
            for path in entries(session_dir):
                if re.fullmatch(r"[a-f0-9]{64}\.json", path.name) is None:
                    continue  # Owner, slice and allocation records are not parent tasks.
                if not tx._safe_private_file(path, tx._transaction_root(common)):
                    _fail(tx, "Implement discovery task is unavailable or unsafe")
                value = tx._load_json(path, "Implement task")
                if not isinstance(value.get("origin"), dict):
                    _fail(tx, "Implement discovery task identity is invalid")
                if milestone.bound_directory(tx, path, value)[0] != str(origin):
                    continue
                task = _task_record(tx, origin, path, root_only=True)
                owner = _owner_record(tx, origin, path, task)
                if owner["state"] != "ACTIVE":
                    continue
                if not args.include_foreign and owner["session_sha256"] != tx._digest_text(args.session_id):
                    continue
                relevant = scope == "." or any(
                    scope == item or scope.startswith(item + "/") or item.startswith(scope + "/")
                    for item in task["scopes"])
                if not relevant:
                    continue
                result["tasks"].append({
                    "task": str(path), "task_sha256": tx._digest_bytes(tx._stable_json(task)),
                    "owner_sha256": tx._digest_bytes(tx._stable_json(owner)),
                    "owner_session_sha256": owner["session_sha256"],
                    "scopes": task["scopes"],
                    "scope_match": "exact" if task["scopes"] == [scope] else "requires_checkpoint",
                })
    if result["tasks"]:
        result["status"] = ("found" if len(result["tasks"]) == 1
                            and result["tasks"][0]["scope_match"] == "exact" else "ambiguous")
    return result


def status(tx, args):
    origin = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(origin)):
        origin, path, task, owner = _load_task(tx, args, allow_foreign_owner=True, allow_closed=True)
        rows = []
        for child in sorted(path.with_suffix(".slices").glob("*.json")):
            value = tx._load_json(child, "slice registration")
            _validate_record(tx, value)
            rows.append({"slice": value["slice_id"], "state": value["state"], "worktree": value["identity"]["worktree"]})
        result = {"status": owner["state"].lower(), "owner_sha256": tx._digest_bytes(tx._stable_json(owner)),
                  "owner_session_sha256": owner["session_sha256"], "slices": rows}
        if task["schema"] == TASK:
            record = milestone.load(tx, path)
            result["destination"] = milestone.recorded_destination(tx, path, task, owner, record)
            if recovery := milestone.branch_recovery(tx, path):
                result["branch_recovery"] = {"phase": recovery["phase"],
                                             "branch": recovery["plan"]["target_ref"],
                                             "preservation_checkout": recovery["plan"]["copy"]}
            if relocation := milestone.relocation_binding(tx, path, task):
                result["relocation"] = {k: relocation[k] for k in ("state", "source", "target", "head")}
            if snapshot := milestone.record_summary(record):
                if owner["state"] == "CLOSED" and snapshot["status"] == milestone.PAUSED:
                    snapshot["status"] = "COMPLETED"
                result["milestone"] = snapshot
            result["allocations"] = [{"task": str(child), "plan_sha256": record["plan_sha256"],
                                      "state": child_owner["state"]}
                                     for child, record, child_owner in _allocations(tx, origin, path)]
        return result


def close(tx, args):
    origin = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(origin)):
        origin, path, task, owner = _load_task(tx, args, allow_closed=True)
        if task["schema"] == TASK:
            if any(child_owner["state"] != "CLOSED"
                   for _, _, child_owner in _allocations(tx, origin, path)):
                _fail(tx, "unfinished continuation allocation prevents parent closure")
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
                if (not _matches_directory(root, record["directory"], path, tx._common_dir(origin))
                        or tx._identity(root)["ref"] != record["identity"]["ref"]):
                    _fail(tx, "execution identity changed before closure")
                _release(tx, root, child, record)
        tx._atomic_json(_owner_path(path), {**owner, "state": "CLOSED"})
        return {"status": "closed"}


def add_parsers(subparsers):
    for action in ("begin", "allocate", "resume", "register", "merge", "prepare", "execute", "discover", "status", "close", "recover-paused-queue", *milestone.ACTIONS):
        parser = subparsers.add_parser("implement-" + action)
        parser.add_argument("--origin-root", required=True)
        parser.add_argument("--session-id", required=True)
        if action in {"begin", "allocate"}:
            parser.add_argument("--intent-sha256", required=True)
            parser.add_argument("--plan-sha256", required=True)
            parser.add_argument("--project-scope", action="append", required=True)
            parser.add_argument("--allow-slice", action="append", required=True)
            if action == "begin":
                parser.add_argument("--objective-contract-sha256")
                parser.add_argument("--allow-human-capture", action="store_true")
        if action not in {"begin", "discover"}:
            parser.add_argument("--task", required=True)
        if action in milestone.ACTIONS:
            milestone.arguments(parser, action)
        if action == "recover-paused-queue":
            parser.add_argument("--expected-owner-sha256", required=True)
        if action == "discover":
            parser.add_argument("--project-scope", required=True)
            parser.add_argument("--include-foreign", action="store_true")
        if action == "allocate":
            parser.add_argument("--expected-task-sha256", required=True)
            parser.add_argument("--expected-owner-sha256", required=True)
        if action == "resume":
            parser.add_argument("--expected-origin-ref", required=True)
            parser.add_argument("--expected-origin-head", required=True)
            parser.add_argument("--intent-sha256", required=True)
            parser.add_argument("--expected-owner-sha256", required=True)
            parser.add_argument("--quiescence-verified", action="store_true")
        if action in {"register", "merge", "prepare", "execute"}:
            parser.add_argument("--slice-id", required=True)
        if action == "register":
            parser.add_argument("--worktree", required=True)
            parser.add_argument("--expected-head", required=True)
            parser.add_argument("--paths", required=True)
            parser.add_argument("--expected-registration-sha256")
            parser.add_argument("--human-capture", action="store_true")
            parser.add_argument("--merge-parent", action="append")
        if action == "execute":
            parser.add_argument("--token", required=True)
            parser.add_argument("--reviewed-tree", required=True)
            parser.add_argument("--message", required=True)


def validate_cli(tx, args):
    """Live entry is the selected installed owner and current native session."""
    from agent_runtime import installed_skills_dir, native_session_id
    try:
        expected = installed_skills_dir() / "commit/scripts/commit_transaction.py"
    except (OSError, ValueError, KeyError, TypeError):
        _fail(tx, "use the complete canonical installed commit owner")
    actual = Path(tx.__file__).absolute()
    if actual != expected or actual.is_symlink() or not (expected.parent / "implement_local.py").is_file():
        _fail(tx, "use the complete canonical installed commit owner")
    if not native_session_id() or native_session_id() != args.session_id:
        _fail(tx, "Implement CLI session differs from the native caller")
    if tx._canonical_repo(str(Path.cwd())) != tx._canonical_repo(args.origin_root):
        _fail(tx, "Implement CLI cwd differs from the recorded origin checkout")


def dispatch(tx, args):
    if args.action.removeprefix("implement-") in milestone.ACTIONS:
        return milestone.dispatch(tx, args)
    action = args.action.removeprefix("implement-")
    return {"begin": begin, "allocate": allocate, "resume": resume, "register": register, "merge": merge, "prepare": prepare,
            "execute": execute, "discover": discover, "status": status, "close": close,
            "recover-paused-queue": milestone.recover_paused_queue}[action](tx, args)
