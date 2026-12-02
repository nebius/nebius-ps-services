"""Materialize an explicit-input three-way merge in an owned candidate only."""
import hashlib
from pathlib import Path

from workflow_state import WorkflowError, digest, read, write


def materialize(primary, reservation):
    import worktree_manager as manager
    from workflow_delivery_target import load
    from workflow_workspace import load as workspace_input
    value = load(primary, reservation["name"])
    if value is None:
        return False
    run_dir = Path(value["intent"]["run_dir"])
    original = workspace_input(run_dir)
    path = Path(reservation["integration_worktree"])
    manager._require_candidate_identity(primary, reservation)
    journal = run_dir / "aggregation/merges" / (reservation["token"] + ".json")
    identity = {"input": original["input_head"], "destination": reservation["source_head"],
                "workflow": reservation["child_head"], "reservation": reservation["token"]}
    if journal.exists():
        intent = read(journal)
        if intent["identity"] != identity:
            raise WorkflowError("RECONCILIATION_REQUIRED", "candidate merge intent changed")
        if intent["status"] == "materialized":
            return True
    else:
        if manager.status_paths(path) or manager._operation_in_progress(path):
            raise WorkflowError("RECONCILIATION_REQUIRED", "candidate changed before merge intent")
        result = manager._run_bytes(["git", "merge-tree", "--write-tree", "--no-messages", "-z",
                                     "--merge-base=" + identity["input"], identity["destination"], identity["workflow"]],
                                    cwd=path, allowed=(0, 1))
        fields = result.stdout.split(b"\0")
        tree = fields.pop(0).decode("ascii")
        stages = [entry.decode("utf-8", "surrogateescape") for entry in fields if entry]
        intent = {"schema": "workflow/merge-intent-v1", "identity": identity,
                  "tree": tree, "stages": stages, "status": "prepared"}
        write(journal, intent, exclusive=True)
    # Git merge-tree uses the declared input even after squash/history rewrite.
    # Its working tree includes conflict markers; its stages retain binary,
    # rename/delete and content conflict evidence for ordinary resolution.
    index_tree = manager._git(path, "write-tree", allowed=(0, 128))
    if index_tree == manager._git(path, "rev-parse", identity["destination"] + "^{tree}"):
        manager._git(path, "read-tree", "-m", "-u", "HEAD", intent["tree"])
    elif index_tree != intent["tree"] and not manager._git(path, "ls-files", "--unmerged"):
        raise WorkflowError("RECONCILIATION_REQUIRED", "interrupted candidate materialization differs from intent")
    if intent["stages"]:
        entries = [entry.encode("utf-8", "surrogateescape") for entry in intent["stages"]]
        names = sorted({entry.split(b"\t", 1)[1] for entry in entries})
        payload = b"".join(b"0 " + b"0" * len(identity["input"]) + b"\t" + name + b"\0" for name in names)
        payload += b"\0".join(entries) + b"\0"
        manager._run_bytes(["git", "update-index", "-z", "--index-info"], cwd=path, input=payload)
    git_path = Path(manager._git(path, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD"))
    expected = identity["workflow"] + "\n"
    if git_path.exists() and git_path.read_text() != expected:
        raise WorkflowError("RECONCILIATION_REQUIRED", "candidate merge parent changed")
    git_path.write_text(expected)
    # `git commit` otherwise reduces an ancestor destination parent and turns
    # this into a one-parent commit. The owner validates the exact two-parent
    # candidate even when the destination still equals the original input.
    mode_path = Path(manager._git(path, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_MODE"))
    mode_path.write_text("no-ff")
    intent["status"] = "materialized"
    write(journal, intent)
    return True


def evidence(primary, reservation):
    """Require review of the whole delta; reject restoration outside that delta."""
    import worktree_manager as manager
    from workflow_delivery_target import load
    from workflow_workspace import load as workspace_input
    target = load(primary, reservation["name"])
    if target is None:
        return None
    run_dir = Path(target["intent"]["run_dir"])
    original = workspace_input(run_dir)
    def paths(before, after):
        return set(manager._git_bytes(primary, "diff", "--name-only", "--no-renames", "-z", before, after).split(b"\0")) - {b""}
    delta = paths(original["input_head"], reservation["child_head"])
    combined = paths(reservation["source_head"], reservation["integration_head"])
    # Destination renames relocate workflow edits. Permit only rename targets
    # whose source was in the workflow delta, not arbitrary new destinations.
    renamed = manager._git_bytes(primary, "diff", "--name-status", "-M", "-z", original["input_head"], reservation["source_head"]).split(b"\0")
    allowed = set(delta)
    index = 0
    while index < len(renamed) and renamed[index]:
        status = renamed[index]
        index += 1
        before = renamed[index]
        index += 1
        if status.startswith((b"R", b"C")):
            after = renamed[index]
            index += 1
            if before in delta:
                allowed.add(after)
    if combined - allowed:
        raise WorkflowError("SEMANTIC_RECONCILIATION_REQUIRED", "combined candidate changes paths outside the workflow delta")
    value = {"schema": "workflow/reconciliation-v1", "input": original["input_head"],
             "destination": reservation["source_head"], "workflow": reservation["child_head"],
             "candidate": reservation["integration_head"], "destination_binding": target["intent_sha256"],
             "delta_sha256": hashlib.sha256(b"\0".join(sorted(delta))).hexdigest(),
             "already_present": not combined}
    path = run_dir / "aggregation/reconciliation" / (digest(value) + ".json")
    if path.exists():
        if read(path) != value:
            raise WorkflowError("RESULT_INVALID", "reconciliation producer changed")
    else:
        write(path, value, exclusive=True)
    return digest(value)
