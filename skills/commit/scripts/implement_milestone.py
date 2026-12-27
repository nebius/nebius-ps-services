"""Protected milestone operations of the Implement commit owner.

Under the repository lock, Git owns delivered content, the task owns authority
and the milestone journal fences transitions. The lead owns acceptance and
job quiescence. Never infer those from Git status.
"""

from __future__ import annotations

from contextlib import nullcontext
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ACTIONS = ("baseline", "deliver", "retire", "release", "restart", "relocate", "restore-branch")
SCHEMA = "commit-transaction.implement-milestone.v1"
# The cumulative path inventory can span many individually bounded slices.
MAX_MILESTONE_BYTES = 2 * 1024 * 1024
MOVING = "DELIVERING"
CLEANUP = "DELIVERED_CLEANUP_PENDING"
PAUSED = "DELIVERED_PAUSED"
CLAIMING = "RESUMING"
OPEN = "RESUMED"


def arguments(parser, action):
    parser.add_argument("--expected-owner-sha256", required=True)
    parser.add_argument("--intent-sha256", required=True)
    parser.add_argument("--quiescence-verified", action="store_true")
    if action == "baseline":
        parser.add_argument("--worktree", required=True)
        parser.add_argument("--expected-ref", required=True)
        parser.add_argument("--expected-head", required=True)
    elif action in {"retire", "relocate", "restore-branch"}:
        parser.add_argument("--worktree", required=True)
        parser.add_argument("--milestone-sha256", required=action != "relocate")
        if action in {"relocate", "restore-branch"}:
            for option in ("checkpoint-id", "checkpoint-sha256", "project-scope", "expected-origin-ref", "expected-origin-head"):
                parser.add_argument("--" + option, required=action == "restore-branch")
        if action == "restore-branch":
            parser.add_argument("--expected-recorded-head", required=True)
    elif action == "deliver":
        parser.add_argument("--reconcile-unapplied", action="store_true")
        parser.add_argument("--expected-origin-ref", required=True)
        parser.add_argument("--expected-origin-head", required=True)
        parser.add_argument("--accepted-commit", required=True)
        parser.add_argument("--reviewed-tree", required=True)
        parser.add_argument("--verification-sha256", required=True)
        parser.add_argument("--drafts-sha256")
        parser.add_argument("--drafts-scope")
        parser.add_argument("--worktree", action="append", required=True)
    elif action == "release":
        parser.add_argument("--completed", action="store_true")
        parser.add_argument("--checkpoint-id", required=True)
        parser.add_argument("--checkpoint-sha256", required=True)
        parser.add_argument("--project-scope", required=True)
    else:
        parser.add_argument("--milestone-sha256", required=True)
        parser.add_argument("--takeover", action="store_true")


def check(tx, ok, reason):
    if not ok:
        raise tx.TransactionError(reason, "milestone_blocked")


def digest(tx, value):
    return tx._digest_bytes(tx._stable_json(value))


def read_journal(tx, journal):
    check(tx, tx._safe_private_file(journal, journal.parent), "unsafe milestone journal")
    fd = os.open(journal, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(MAX_MILESTONE_BYTES + 1)
    check(tx, len(raw) <= MAX_MILESTONE_BYTES, "milestone journal too large")
    value = json.loads(raw)
    check(tx, isinstance(value, dict), "invalid milestone journal")
    return value


def load(tx, path):
    journal = path.with_suffix(".milestone.json")
    if not journal.exists() and not journal.is_symlink():
        return None
    record = read_journal(tx, journal)
    check(
        tx,
        record.get("schema") == SCHEMA
        and record.get("status") in (MOVING, CLEANUP, PAUSED, CLAIMING, OPEN)
        and isinstance(record.get("delivery"), dict)
        and digest(tx, record["delivery"]) == record.get("milestone_sha256")
        and record["delivery"].get("task") == digest(tx, tx._load_json(path, "task")),
        "invalid milestone identity",
    )
    return record


def save(tx, path, record):
    check(tx, len(tx._stable_json(record)) <= MAX_MILESTONE_BYTES, "milestone journal too large")
    tx._atomic_json(path.with_suffix(".milestone.json"), record)


def summary(tx, path):
    return record_summary(load(tx, path))


def record_summary(record):
    if not record:
        return None
    data = record["delivery"]
    result = {
        "status": record["status"],
        "milestone_sha256": record["milestone_sha256"],
        "commit": data["commit"],
        "branch": data["ref"],
        "worktrees": len(data["trees"]),
        "retired": sum(record.get("retirement", {}).get(t["ref"]) == "done" for t in data["trees"]),
        "delivery_owner_sha256": data["owner"],
    }
    if data.get("drafts"):
        result["drafts"] = data["drafts"]
    if "receiver" in record:
        result["base"] = record["receiver"]["head"]
    return result


def relocation_binding(tx, path, task):
    """An issued family stays immutable. Only its released owner can bind a new checkout."""
    parent = Path(task.get("parent_task", path))
    location = parent.with_suffix(".destination.json")
    if not os.path.lexists(location):
        return None
    common = Path(task["origin"]["common_dir"])
    check(tx, tx._safe_private_file(location, tx._transaction_root(common)),
          "unsafe destination binding")
    value = tx._load_json(location, "destination")
    task_digest = task.get("parent_task_sha256") or digest(tx, task)
    keys = {"task", "milestone", "source", "target", "directory", "source_directory",
            "state", "head", "source_ref", "target_ref", "contents"}
    if "pause" in value:
        keys.add("pause")
        pause = value["pause"]
        check(tx, isinstance(pause, dict) and set(pause) == {"checkpoint", "owner", "family", "queue", "receiver_fence"}
              and all(tx._valid_digest(pause[k]) for k in ("checkpoint", "owner", "family"))
              and (pause["queue"] is None or tx._valid_digest(pause["queue"]))
              and (pause["receiver_fence"] is None or isinstance(pause["receiver_fence"], str)
                   and Path(pause["receiver_fence"]).is_absolute()
                   and Path(pause["receiver_fence"]).name == "implement-paused-relocation.json"),
              "invalid paused transfer")
    check(tx, set(value) == keys and value["task"] == task_digest
          and (tx._valid_digest(value["milestone"]) or ("pause" in value and value["milestone"] is None))
          and value["state"] in ("prepared", "bound") and tx._valid_object(value["head"])
          and all(isinstance(value[k], str) and Path(value[k]).is_absolute() for k in ("source", "target"))
          and value["source"] != value["target"] and value["source_ref"] != value["target_ref"]
          and all(tx.REF_RE.fullmatch(value[k]) for k in ("source_ref", "target_ref"))
          and all(tx._implement._valid_directory(value[k]) for k in ("directory", "source_directory"))
          and tx._valid_digest(value["contents"]), "invalid destination binding")
    return value


def bound_directory(tx, path, task):
    binding = relocation_binding(tx, path, task)
    if binding:
        if binding["state"] == "prepared":
            return binding["source"], binding["source_directory"]
        return binding["target"], binding["directory"]
    return task["origin"]["worktree"], task["origin_directory"]


def recorded_destination(tx, path, task, owner, record):
    """Describe the bound human checkout without acquiring a release or inspecting live Git."""
    origin = task["origin"]
    if not record:
        binding = baseline_binding(tx, path, owner, record)
        source = (binding or {}).get("reconciliation") or origin
        ref, head = source["ref"], source["head"]
    elif record["status"] == OPEN:
        receiver = record["receiver"]
        ref, head = receiver["ref"], receiver["head"]
    else:
        # An interrupted receiver claim does not transfer the delivery destination.
        delivery = record["delivery"]
        ref, head = delivery["ref"], delivery["before"]
        binding = relocation_binding(tx, path, task)
        if binding and binding["state"] == "bound" and binding["milestone"] == record["milestone_sha256"]:
            head = delivery["commit"]
    location, _ = bound_directory(tx, path, task)
    return {"worktree": location, "ref": ref, "head": head}


def branch_recovery(tx, path):
    journal = path.with_suffix(".branch-recovery.json")
    if not os.path.lexists(journal):
        return None
    value = read_journal(tx, journal)
    check(tx, value.get("phase") in {"prepared", "restored"} and isinstance(value.get("plan"), dict)
          and value["plan"].get("task") == digest(tx, tx._load_json(path, "task")),
          "invalid recorded-branch recovery journal")
    return value


def require_recovery_finished(tx, path):
    recovery = branch_recovery(tx, path)
    check(tx, not recovery or recovery["phase"] == "restored", "finish recorded-branch recovery first")


def relocation_pending(binding):
    if not binding:
        return False
    fence = binding.get("pause", {}).get("receiver_fence")
    return binding["state"] == "prepared" or bool(fence and os.path.lexists(fence))


def require_open(tx, path):
    require_recovery_finished(tx, path)
    if os.path.lexists(path.with_suffix(".destination.json")):
        binding = relocation_binding(tx, path, tx._load_json(path, "parent task"))
        check(tx, not relocation_pending(binding), "finish the prepared relocation first")
    record = load(tx, path)
    check(
        tx,
        not record or record["status"] == OPEN,
        "milestone outstanding; reconcile delivery or resume its release",
    )


def git(tx, root, *args, check_result=True):
    return tx._run_git(root, ("--no-replace-objects", "--literal-pathspecs", *args), check=check_result)


def ancestor(tx, root, before, after):
    result = git(tx, root, "merge-base", "--is-ancestor", before, after, check_result=False)
    check(tx, result.returncode in (0, 1), "cannot verify branch history")
    return result.returncode == 0


def feature(tx, root):
    current = tx._implement._registered(tx, root, tx._common_dir(root))
    tx._safety_checks(root, allow_default_branch=False)
    check(tx, current["branch"] not in {"main", "master"}, "select a non-default feature branch")
    tx._implement.assert_unreserved(tx, root)
    tx._implement._assert_root_unclaimed(tx, root)
    check(
        tx,
        not tx._active_worktree_claims(tx._primary_worktree(root), current["ref"]),
        "destination belongs to another workflow",
    )
    return current


def postimages(tx, root, commit, paths):
    """Hash literal path, mode, type and Git object. Include explicit absence."""
    entries = {name: None for name in paths}
    for i in range(0, len(paths), 100):
        rows = git(tx, root, "ls-tree", "-z", commit, "--", *paths[i : i + 100]).stdout
        for row in rows.split(b"\0"):
            if row:
                entry, name = row.split(b"\t", 1)
                entries[os.fsdecode(name)] = entry.decode("ascii")
    return digest(tx, entries)


def clean_paths(tx, root, paths):
    if not paths:
        return
    for i in range(0, len(paths), 100):
        batch = paths[i : i + 100]
        status = git(
            tx, root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored=matching", "--", *batch
        ).stdout
        check(tx, not status, "uncommitted destination overlap; preserve and reconcile first")


def changed_paths(tx, root, before, after):
    names = git(
        tx, root, "diff-tree", "--no-commit-id", "-r", "--no-renames", "-z", "--name-only", before, after
    ).stdout
    return {os.fsdecode(name) for name in names.split(b"\0") if name}


def accepted(tx, root, path, task, owner, previous, target):
    """Every outstanding committed contribution must reach the reviewed result."""
    impl = tx._implement
    family = impl._allocations(tx, root, path)
    impl._slice_ids(
        tx,
        sorted(
            [
                *task["allowed_slices"],
                *(unit for _, definition, _ in family for unit in definition["allowed_slices"]),
            ]
        ),
    )
    for _, _, child in family:
        check(
            tx,
            child["state"] == "CLOSED"
            or (
                child["parent_owner_sha256"] == digest(tx, owner)
                and child["session_sha256"] == owner["session_sha256"]
                and child["receipt_sha256"] == owner["receipt_sha256"]
            ),
            "reconcile active child ownership before delivery",
        )
    delivered = set(previous.get("settled", [])) if previous else set()
    # Slice records are immutable after settlement. Store their aggregate by
    # stable slice identity so a later squash need not retain old Git objects.
    settled, allowed, refs = set(), set(), {}
    paths = set(previous.get("paths", []))
    tip = False
    for parent, definition, _ in [(path, task, owner), *family]:
        for row in sorted(parent.with_suffix(".slices").glob("*.json")):
            check(
                tx, tx._safe_private_file(row, tx._transaction_root(tx._common_dir(root))), "unsafe slice record"
            )
            record = tx._load_json(row, "slice")
            impl._validate_record(tx, record)
            check(
                tx,
                record["task_sha256"] == digest(tx, definition)
                and record["slice_id"] in definition["allowed_slices"]
                and record["state"] in ("COMMITTED", "NOOP"),
                "unfinished or foreign slice",
            )
            unit = record["slice_id"]
            settled.add(unit)
            if unit in delivered:
                continue
            identity = record["identity"]
            if not record["human_capture"]:
                location = (identity["worktree"], record["directory"])
                binding, grants = refs.setdefault(identity["ref"], (location, set()))
                check(tx, binding == location, "slice branch reused")
                grants.add(parent)
            if record["state"] == "COMMITTED":
                commit = record["claim"]["result"]["commit"]
                check(tx, ancestor(tx, root, commit, target), "committed work missing from candidate")
                tip |= commit == target and not record["human_capture"]
                allowed.update(record["paths"])
                if not record["human_capture"]:
                    # The human branch may already contain part or all of this
                    # slice. Bind its actual changes, not unused allowances.
                    paths.update(changed_paths(tx, root, identity["head"], commit).intersection(record["paths"]))
    check(tx, delivered <= settled and tip, "no new accepted task commit at candidate tip")
    return sorted(settled), allowed, paths, refs


def baseline_binding(tx, path, owner, record):
    location = path.with_suffix(".baseline.json")
    if not location.exists() and not location.is_symlink():
        return None
    check(tx, tx._safe_private_file(location, path.parent), "unsafe baseline binding")
    binding = tx._load_json(location, "baseline")
    check(tx, binding["task"] == owner["task_sha256"], "foreign baseline binding")
    if record and binding["generation"] != record["milestone_sha256"]:
        check(tx, record["status"] == OPEN, "baseline generation changed")
        return None
    return binding


def initial_reconciliation(tx, root, path, task, current, target, binding):
    """Prove a pre-milestone change of destination from a closed scoped merge."""
    if current["ref"] == task["origin"]["ref"]:
        return None
    pinned = binding.get("reconciliation") if binding else None
    check(tx, not binding or pinned, "baseline destination changed")
    matches = []
    for child, definition, owner in tx._implement._allocations(tx, root, path):
        origin = definition["origin"]
        if (
            owner["state"] != "CLOSED"
            or definition["scopes"] != task["scopes"]
            or any(origin[k] != current[k] for k in ("ref", "repo_root", "worktree", "common_dir"))
            or definition["receipt_base_head"] != origin["head"]
            or not ancestor(tx, root, origin["head"], current["head"])
        ):
            continue
        for row in child.with_suffix(".slices").glob("*.json"):
            check(tx, tx._safe_private_file(row, tx._transaction_root(tx._common_dir(root))), "unsafe slice record")
            saved = tx._load_json(row, "slice")
            tx._implement._validate_record(tx, saved)
            if (
                saved["state"] != "COMMITTED"
                or saved["human_capture"]
                or saved["task_sha256"] != digest(tx, definition)
                or saved["slice_id"] not in definition["allowed_slices"]
                or saved["identity"]["head"] != origin["head"]
                or len(saved["merge_parents"]) != 1
            ):
                continue
            commit = saved["claim"]["result"]["commit"]
            incoming = saved["merge_parents"][0]
            parents = git(tx, root, "rev-list", "--parents", "-n", "1", commit).stdout.decode().split()
            if (
                parents == [commit, origin["head"], incoming]
                and ancestor(tx, root, task["origin"]["head"], incoming)
                and ancestor(tx, root, commit, target)
                and git(tx, root, "rev-parse", commit + "^{tree}").stdout.decode().strip() == saved["claim"]["candidate"]
            ):
                proof = {"ref": origin["ref"], "head": origin["head"], "commit": commit}
                if not pinned or pinned == proof:
                    matches.append(proof)
    check(tx, len(matches) == 1, "expected one closed reconciliation of the original and current branches")
    return matches[0]


def baseline(tx, args, root, path, task, owner, current, record):
    require_open(tx, path)
    lane = tx._canonical_repo(args.worktree)
    check(
        tx,
        str(lane) == args.worktree and not lane.is_relative_to(root) and not root.is_relative_to(lane),
        "baseline must be an independent worktree",
    )
    identity = feature(tx, lane)
    previous = baseline_binding(tx, path, owner, record)
    proof = None if record else initial_reconciliation(tx, root, path, task, current, identity["head"], previous)
    source = record["receiver"] if record else proof or task["origin"]
    check(
        tx,
        identity["common_dir"] == current["common_dir"]
        and current["ref"] == source["ref"]
        and ancestor(tx, root, source["head"], current["head"])
        and ancestor(tx, root, source["head"], identity["head"])
        and (not record or identity["head"] == source["head"])
        and identity["ref"] == args.expected_ref
        and identity["head"] == args.expected_head
        and not tx._status(lane),
        "baseline identity changed or dirty",
    )
    binding = {
        "task": owner["task_sha256"],
        "generation": record["milestone_sha256"] if record else None,
        "path": str(lane),
        "ref": identity["ref"],
        "directory": tx._implement._directory(lane),
    }
    if proof:
        binding["reconciliation"] = proof
    check(tx, not previous or previous == binding, "baseline cannot be replaced")
    if not previous:
        tx._atomic_json(path.with_suffix(".baseline.json"), binding)
    return {"status": "bound", "ref": identity["ref"]}


def clean_lane(tx, lane):
    identity = feature(tx, lane)
    tx._implement._check_paths(tx, lane, [], [])
    check(
        tx,
        not git(tx, lane, "status", "--porcelain=v1", "-z", "--ignored", "-uall").stdout,
        "lane content changed or unresolved ignored files",
    )
    return identity


def recheck_lane(tx, tree, current):
    lane = Path(tree["path"])
    check(
        tx,
        lane.resolve(strict=True) == lane
        and tx._implement._directory(lane) == tree["directory"]
        and str(tx._common_dir(lane)) == current["common_dir"],
        "lane path replaced",
    )
    identity = clean_lane(tx, lane)
    check(
        tx,
        identity["common_dir"] == current["common_dir"]
        and identity["ref"] == tree["ref"]
        and identity["head"] == tree["head"],
        "lane identity changed",
    )


def inventory(tx, root, locations, target, refs, binding):
    check(tx, binding and binding["path"] in locations, "missing recorded baseline")
    check(tx, binding["ref"] not in refs, "baseline must be separate from slice worktrees")
    refs[binding["ref"]] = ((binding["path"], binding["directory"]), set())
    trees = []
    for location in locations:
        lane = tx._canonical_repo(location)
        check(
            tx,
            lane != root
            and str(lane) == location
            and not lane.is_relative_to(root)
            and not root.is_relative_to(lane),
            "expected a separate task worktree",
        )
        identity = clean_lane(tx, lane)
        ref = identity["ref"]
        observed = tx._implement._directory(lane)
        (registered, expected), grants = refs.get(ref, ((None, None), set()))
        # Older numeric registrations must satisfy the same grant checks as
        # execution. The baseline and all retirement retries use exact pins.
        check(
            tx,
            identity["common_dir"] == str(tx._common_dir(root))
            and ref not in {t["ref"] for t in trees}
            and registered == location
            and (
                expected == observed
                or (
                    grants
                    and all(
                        tx._implement._matches_directory(lane, expected, grant, Path(identity["common_dir"]))
                        for grant in grants
                    )
                )
            )
            and tx._implement._directory(lane) == observed,
            "lane must be registered or the promoted baseline",
        )
        if location == binding["path"]:
            check(tx, identity["head"] == target, "promote the exact reviewed baseline before delivery")
        check(tx, ancestor(tx, root, identity["head"], target), "lane is not integrated")
        trees.append(
            {"path": location, "ref": ref, "head": identity["head"], "directory": observed}
        )
    for ref, ((location, _), _) in refs.items():
        if ref not in {t["ref"] for t in trees}:
            absent(tx, root, {"path": location, "ref": ref})
    return trees


def detached(tx, root, tree):
    rows = git(tx, root, "worktree", "list", "--porcelain", "-z").stdout.split(b"\0")
    check(
        tx,
        not os.path.lexists(tree["path"])
        and b"worktree " + os.fsencode(tree["path"]) not in rows
        and b"branch " + tree["ref"].encode() not in rows,
        "worktree or branch still registered",
    )


def absent(tx, root, tree):
    detached(tx, root, tree)
    check(
        tx,
        git(tx, root, "show-ref", "--verify", "--quiet", tree["ref"], check_result=False).returncode == 1,
        "retirement pending; verify local branch",
    )


def verify_result(tx, root, data, current, *, exact):
    if exact:
        check(
            tx, current["ref"] == data["ref"] and current["head"] == data["commit"], "delivery destination changed"
        )
    check(
        tx,
        postimages(tx, root, current["head"], data["paths"]) == data["postimages"],
        "delivered content changed; reconcile the affected paths",
    )
    if exact:
        clean_paths(tx, root, data["changed"])
        check(
            tx,
            tx._implement._remainder(tx, root, data["changed"]) == data["remainder"],
            "unrelated content or staging changed; reconcile before retirement",
        )


def reconcile_unapplied(tx, root, path, current, record):
    """Unfence preparation only with proof that the proposed update did not land."""
    data = record["delivery"]
    check(
        tx,
        record["status"] == MOVING
        and current["ref"] == data["ref"]
        and ancestor(tx, root, data["before"], current["head"])
        and not ancestor(tx, root, data["commit"], current["head"])
        and postimages(tx, root, data["before"], data["changed"])
        == postimages(tx, root, current["head"], data["changed"]),
        "cannot establish an unapplied delivery",
    )
    clean_paths(tx, root, data["changed"])
    prior = None
    if data["previous"]:
        previous = path.with_suffix(".previous.json")
        prior = read_journal(tx, previous)
        check(
            tx,
            prior["status"] == OPEN
            and prior["milestone_sha256"] == data["previous"]
            and digest(tx, prior["delivery"]) == data["previous"]
            and prior["delivery"]["task"] == data["task"],
            "previous release changed",
        )
    check(tx, feature(tx, root) == current, "destination moved during reconciliation")
    tx._atomic_json(path.with_suffix(".blocked.json"), record)
    if prior:
        save(tx, path, prior)
    else:
        path.with_suffix(".milestone.json").unlink()
        tx._fsync_directory(path.parent)
    return {"status": "DELIVERY_BLOCKED"}


def verified_drafts(tx, task, data, previous=None):
    ref = data.get("drafts")
    prior = (previous or {}).get("drafts")
    if not ref:
        check(tx, not prior or not verified_drafts(tx, task, previous), "unresolved drafts omitted")
        return False
    scope = ref["scope"]
    check(tx, scope in task["scopes"] or scope == "." and not task["scopes"], "invalid draft scope")
    identity = {"common_dir": task["origin"]["common_dir"], "scope": scope}
    bucket = tx._digest_bytes(json.dumps(identity, sort_keys=True).encode())
    directory = tx._codex_home() / "implement-checkpoints" / bucket
    source = Path(__file__).resolve().parents[2] / "implement/scripts/delivery_drafts.py"
    spec = importlib.util.spec_from_file_location("delivery_drafts", source)
    drafts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(drafts)
    key = ref["sha256"]
    archive = drafts.packet_path(directory, key)
    check(tx, tx._safe_private_file(archive, tx._codex_home()), "unsafe draft archive")
    manifest = drafts.verify(directory, key, identity, data["task"], data["commit"])
    if prior:
        check(tx, prior["scope"] == scope, "draft scope changed")
        earlier = drafts.verify(directory, prior["sha256"], identity, data["task"], previous["commit"])
        check(tx, drafts.pending_entries(earlier) <= {drafts.canonical(entry) for entry in manifest["entries"]},
              "unresolved drafts omitted")
    return bool(drafts.pending_entries(manifest))


def deliver(tx, args, root, path, task, owner, current, record):
    previous = record["delivery"] if record else {}
    initial = not record or record["status"] == OPEN
    target = args.accepted_commit
    key, scope = args.drafts_sha256, args.drafts_scope
    check(tx, (key is None and scope is None) or (tx._valid_digest(key) and scope), "incomplete draft binding")
    drafts = {"sha256": key, "scope": scope} if key else None
    if initial or (record["status"] == MOVING and not args.reconcile_unapplied):
        store = queue_store(tx, root, args.session_id)
        if store:
            store.check_delivery(key)
    check(
        tx,
        tx._valid_object(target)
        and tx._valid_digest(args.verification_sha256)
        and tx._valid_object(args.reviewed_tree)
        and tx._valid_object(args.expected_origin_head),
        "invalid milestone evidence",
    )
    if initial:
        check(tx, not args.reconcile_unapplied, "no interrupted delivery")
        binding = baseline_binding(tx, path, owner, record)
        proof = None if record else initial_reconciliation(tx, root, path, task, current, target, binding)
        check(tx, (binding or {}).get("reconciliation") == proof, "baseline destination changed")
        destination = record["receiver"] if record else proof or task["origin"]
        ref, source = destination["ref"], destination["head"]
        before = args.expected_origin_head
        check(
            tx,
            current["ref"] == ref == args.expected_origin_ref
            and current["head"] == before
            and ancestor(tx, root, source, before)
            and ancestor(tx, root, before, target),
            "destination changed; integrate and verify in isolation",
        )
        check(
            tx,
            git(tx, root, "rev-parse", target + "^{tree}").stdout.decode().strip() == args.reviewed_tree,
            "candidate tree differs from review",
        )
        settled, allowed, contributions, refs = accepted(tx, root, path, task, owner, previous, target)
        changed = sorted(changed_paths(tx, root, before, target))
        check(tx, set(changed) <= allowed, "delivery includes changes outside registered paths")
        tx._implement._check_paths(tx, root, changed, task["scopes"])
        clean_paths(tx, root, changed)
        paths = sorted(contributions.union(changed))
        trees = inventory(tx, root, args.worktree, target, refs, binding)
        integration = git(tx, root, "merge-base", before, "refs/remotes/origin/HEAD", check_result=False)
        integration_base = integration.stdout.decode().strip() if not integration.returncode else None
        data = {
            "task": owner["task_sha256"],
            "owner": args.expected_owner_sha256,
            "ref": ref,
            "before": before,
            "commit": target,
            "tree": args.reviewed_tree,
            "baseline": binding["path"],
            "integration_base": integration_base,
            "evidence": args.verification_sha256,
            "drafts": drafts,
            "settled": settled,
            "trees": trees,
            "changed": changed,
            "paths": paths,
            "postimages": postimages(tx, root, target, paths),
            "remainder": tx._implement._remainder(tx, root, changed),
            "previous": record["milestone_sha256"] if record else None,
        }
        verified_drafts(tx, task, data, previous)
        if record:
            tx._atomic_json(path.with_suffix(".previous.json"), record)
        record = {"schema": SCHEMA, "delivery": data, "status": MOVING, "milestone_sha256": digest(tx, data)}
        largest = {**record, "retirement": {tree["ref"]: "deleting" for tree in trees}}
        check(tx, len(tx._stable_json(largest)) + 4096 < MAX_MILESTONE_BYTES, "milestone exceeds journal bound")
        save(tx, path, record)
    data = record["delivery"]
    check(
        tx,
        record["status"] in (MOVING, CLEANUP, PAUSED)
        and (data["before"], data["ref"], data["commit"], data["tree"], data["evidence"])
        == (
            args.expected_origin_head,
            args.expected_origin_ref,
            target,
            args.reviewed_tree,
            args.verification_sha256,
        )
        and drafts == data.get("drafts")
        and args.worktree == [t["path"] for t in data["trees"]],
        "changed delivery request",
    )
    if args.reconcile_unapplied:
        return reconcile_unapplied(tx, root, path, current, record)
    verified_drafts(tx, task, data)
    if record["status"] != MOVING:
        check(
            tx,
            current["ref"] == data["ref"] and ancestor(tx, root, target, current["head"]),
            "delivery branch or history changed",
        )
    if record["status"] == MOVING and current["head"] == data["before"] and current["head"] != target:
        tx._implement._check_paths(tx, root, data["changed"], task["scopes"])
        clean_paths(tx, root, data["changed"])
        for tree in data["trees"]:
            recheck_lane(tx, tree, current)
        check(
            tx,
            tx._implement._remainder(tx, root, data["changed"]) == data["remainder"]
            and current["ref"] == data["ref"]
            and feature(tx, root) == current,
            "preflight drift",
        )
        verified_drafts(tx, task, data)
        git(tx, root, "merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", "--no-squash", target)
    verify_result(tx, root, data, feature(tx, root), exact=record["status"] == MOVING)
    if record["status"] == MOVING:
        save(tx, path, {**record, "status": CLEANUP})
    return summary(tx, path)


def retire(tx, args, root, path, task, owner, current, record):
    check(
        tx,
        record and record["status"] == CLEANUP and args.milestone_sha256 == record["milestone_sha256"],
        "verified delivery required",
    )
    data = record["delivery"]
    check(
        tx,
        current["ref"] == data["ref"] and ancestor(tx, root, data["commit"], current["head"]),
        "destination moved before retirement",
    )
    verify_result(tx, root, data, current, exact=False)
    tree = next((t for t in data["trees"] if t["path"] == args.worktree), None)
    check(tx, tree is not None, "unknown retirement target")
    if args.worktree == data["baseline"]:
        for other in data["trees"]:
            if other != tree:
                absent(tx, root, other)
    progress = record.setdefault("retirement", {})
    key = tree["ref"]
    phase = progress.get(key)
    if phase == "done":
        absent(tx, root, tree)
        return {"status": "retired"}
    lane = Path(tree["path"])
    if os.path.lexists(lane):
        check(tx, phase in (None, "removing"), "retirement path replaced")
        if phase is None:
            recheck_lane(tx, tree, current)
            progress[key] = "removing"
            save(tx, path, record)
        # The journal records intent. A writer can still change the tree
        # during publication, including files native removal would ignore.
        check(tx, feature(tx, root) == current, "retirement destination changed")
        recheck_lane(tx, tree, current)
        verified_drafts(tx, task, data)
        git(tx, root, "worktree", "remove", "--", str(lane))
    else:
        check(tx, phase in ("removing", "deleting"), "worktree disappeared without removal intent")
    detached(tx, root, tree)
    tip = git(tx, root, "show-ref", "--verify", "--hash", key, check_result=False)
    if tip.returncode == 0:
        check(tx, tip.stdout.decode().strip() == tree["head"], "retirement branch changed")
        if phase != "deleting":
            progress[key] = "deleting"
            save(tx, path, record)
        detached(tx, root, tree)
        check(
            tx,
            feature(tx, root) == current
            and ancestor(tx, root, tree["head"], current["head"])
            and git(tx, root, "show-ref", "--verify", "--hash", key).stdout == tip.stdout,
            "retirement branch changed",
        )
        verified_drafts(tx, task, data)
        git(tx, root, "branch", "-d", "--", key.removeprefix("refs/heads/"))
    else:
        check(tx, phase == "deleting", "branch missing without deletion intent")
    absent(tx, root, tree)
    progress[key] = "done"
    save(tx, path, record)
    return {"status": "retired"}


def handoff(tx, task, ref, key):
    scope = ref["scope"]
    check(
        tx,
        (scope == "." or scope in task["scopes"])
        and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", ref["id"])
        and tx._valid_digest(ref["sha256"]),
        "invalid handoff binding",
    )
    identity = {"common_dir": task["origin"]["common_dir"], "scope": scope}
    bucket = tx._digest_bytes(json.dumps(identity, sort_keys=True).encode())
    home = tx._codex_home()
    path = home / "implement-checkpoints" / bucket / (ref["id"] + ".md")
    check(
        tx,
        tx._safe_private_file(path, home) and path.stat().st_size <= 2 * 1024 * 1024,
        "private handoff unavailable",
    )
    data = path.read_bytes()
    header, _, body = data.partition(b"\n")
    prefix = b"<!-- implement-checkpoint:v1 "
    check(
        tx,
        tx._digest_bytes(data) == ref["sha256"]
        and header.startswith(prefix)
        and header.endswith(b" -->")
        and body.strip(),
        "handoff changed",
    )
    metadata = json.loads(header[len(prefix) : -4])
    check(
        tx,
        isinstance(metadata, dict)
        and metadata.get("identity") == identity
        and metadata.get("quiescence") == "verified"
        and metadata.get("task_id") == ref["id"]
        and metadata.get("source_session_id") == ref["source"]
        and metadata.get("host") == os.environ.get("SKILLS_AGENT", "codex")
        and metadata.get("milestone_sha256") == key
        and metadata.get("drafts_sha256") == ref.get("drafts_sha256"),
        "unverified or unrelated handoff",
    )


def queue_store(tx, root, session):
    if os.environ.get("SKILLS_AGENT", "codex") != "codex":
        return None
    support = tx._load_skill_support("implement-heartbeat", tx.__file__, "commit/scripts/commit_transaction.py")
    return support["implement_heartbeat_state"].Store(tx._codex_home(), str(root), session)


def final_acceptance(tx, root, task, scope, data):
    identity = {"common_dir": task["origin"]["common_dir"], "scope": scope}
    bucket = tx._digest_bytes(json.dumps(identity, sort_keys=True).encode())
    key = data["evidence"]
    path = tx._codex_home() / "implement-checkpoints" / bucket / ("implement-acceptance-" + key + ".json")
    check(tx, tx._safe_private_file(path, tx._codex_home()), "verified objective acceptance receipt required")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(2 * 1024 * 1024 + 1)
    check(tx, len(raw) <= 2 * 1024 * 1024 and tx._digest_bytes(raw) == key, "objective acceptance changed")
    owner = tx._load_skill_support("objective-acceptance", tx.__file__,
                                   "commit/scripts/commit_transaction.py")["objective_acceptance"]
    try:
        packet = json.loads(raw)
        catalog = owner.validate(packet, grant_plan=task["plan_sha256"], scope=scope, candidate=data["commit"])
        expected = task.get("objective_contract_sha256", owner.scope_digest(task["receipt_sha256"], {"mode": "design"}))
        check(tx, owner.scope_digest(catalog["objective_sha256"], catalog["scope"]) == expected,
              "acceptance scope differs from the granted objective")
        owner.check_candidate(root, packet, catalog)
    except (ValueError, RuntimeError, OSError, KeyError, subprocess.SubprocessError) as error:
        raise tx.TransactionError("objective acceptance is incomplete: " + str(error), "milestone_blocked") from error


def release(tx, args, root, path, task, owner, current, record):
    check(tx, record and record["status"] in (CLEANUP, PAUSED), "no verified delivery to release")
    data = record["delivery"]
    check(
        tx,
        current["ref"] == data["ref"] and ancestor(tx, root, data["commit"], current["head"]),
        "release branch or history changed",
    )
    verify_result(tx, root, data, current, exact=False)
    for tree in data["trees"]:
        absent(tx, root, tree)
        check(tx, record.get("retirement", {}).get(tree["ref"]) == "done", "missing retirement receipt")
    ref = {
        "scope": args.project_scope,
        "id": args.checkpoint_id,
        "source": args.session_id,
        "sha256": args.checkpoint_sha256,
    }
    key = record["milestone_sha256"]
    pending = verified_drafts(tx, task, data)
    if data.get("drafts"):
        check(tx, ref["scope"] == data["drafts"]["scope"], "draft scope changed")
        ref["drafts_sha256"] = data["drafts"]["sha256"]
    check(tx, not (pending and args.completed), "unfinished drafts prevent final closure")
    handoff(tx, task, ref, key)
    if args.completed:
        check(tx, args.project_scope == "." or all(s == args.project_scope or s.startswith(args.project_scope + "/")
                                                   for s in task["scopes"]),
              "final acceptance must cover the granted project scope")
        check(tx, git(tx, root, "diff", "--quiet", "--no-ext-diff", data["commit"], current["head"],
                      "--", args.project_scope, check_result=False).returncode == 0,
              "project changed since objective verification")
        final_acceptance(tx, root, task, args.project_scope, data)
    store = queue_store(tx, root, args.session_id)
    try:
        queue = store.milestone_snapshot(
            key, require_complete=args.completed, drafts_sha256=ref.get("drafts_sha256"),
            acceptance_sha256=data["evidence"] if args.completed else None,
        ) if store else None
    except ValueError as exc:
        reason = "verify the inactive queue and matching milestone seal"
        if args.completed:
            reason += " and resolve pending work or planner decisions before final closure"
        raise tx.TransactionError(reason, "milestone_blocked") from exc
    if args.completed:
        check(
            tx,
            all(child["state"] == "CLOSED" for _, _, child in tx._implement._allocations(tx, root, path)),
            "active children prevent final closure",
        )
    released = {**record, "status": PAUSED, "handoff": ref, "queue": queue}
    if record["status"] == PAUSED:
        check(tx, record == released, "changed milestone release")
    else:
        check(tx, current == feature(tx, root), "release destination changed")
        save(tx, path, released)
    if args.completed:
        check(tx, current == feature(tx, root), "final destination changed")
        tx._atomic_json(tx._implement._owner_path(path), {**owner, "state": "CLOSED"})
        return {**summary(tx, path), "status": "COMPLETED"}
    return summary(tx, path)


def relocation_checkout(tx, root):
    """Read a registered worktree, including the transient detached source."""
    check(tx, tx._canonical_repo(str(root)) == root, "checkout path changed")
    row = tx._implement._worktree_registration(tx, root)
    check(tx, b"locked" not in row, "checkout is locked")
    result = git(tx, root, "symbolic-ref", "--quiet", "HEAD", check_result=False)
    check(tx, result.returncode in (0, 1), "cannot observe checkout branch")
    ref = result.stdout.strip() if result.returncode == 0 else None
    check(tx, row.get(b"branch") == ref and (b"detached" in row) == (ref is None)
          and row.get(b"HEAD") == git(tx, root, "rev-parse", "HEAD").stdout.strip(),
          "checkout registration changed")
    return ref.decode() if ref else None


def relocation_contents(tx, root):
    # ls-files --stage alone cannot distinguish intent-to-add from a staged empty blob.
    staged = git(tx, root, "diff", "--cached", "--raw", "--no-abbrev", "-z", "--no-renames",
                 "--no-ext-diff", "--ita-invisible-in-index", "HEAD", "--").stdout
    return digest(tx, [tx._implement._remainder(tx, root, []), tx._digest_bytes(staged)])


def pending_files(tx, root):
    """Capture staged entries and raw working contents for each Git-visible edit."""
    rows = git(tx, root, "status", "--porcelain=v1", "--no-renames", "--untracked-files=all", "-z").stdout
    entries = {}
    for row in git(tx, root, "ls-files", "--stage", "-z").stdout.split(b"\0"):
        if row:
            entry, name = row.split(b"\t", 1)
            entries[name] = entry
    pending = {}
    for row in filter(None, rows.split(b"\0")):
        name = os.fsdecode(row[3:])
        check(tx, name not in pending and row[2:3] == b" " and not Path(name).is_absolute()
              and ".." not in Path(name).parts, "ambiguous pending path")
        contents = hashlib.sha256()
        tx._implement._hash_working_file(tx, root, name, contents)
        pending[name] = (row[:2].decode("ascii"), entries.get(row[3:], b"").decode("ascii"), contents.hexdigest())
    return pending


def recovery_target(tx, root, current, destination, expected_tip, path):
    ref = destination["ref"]
    remote = git(tx, root, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    default = remote.stdout.decode().strip().removeprefix("refs/remotes/origin/")
    check(tx, tx.REF_RE.fullmatch(ref) and ref.removeprefix("refs/heads/") not in {default, "main", "master"},
          "recorded destination must be a non-default feature")
    tip = git(tx, root, "show-ref", "--verify", "--hash", ref).stdout.decode().strip()
    check(tx, tip == expected_tip and ancestor(tx, root, destination["head"], tip),
          "recorded feature tip changed or diverged")
    common = tx._common_dir(root)
    tx._implement.assert_ref_unreserved(tx, common, ref)
    tx._implement._assert_claim_inactive(tx, root, tx._claim_path_for_ref(common, ref))
    check(tx, not tx._active_worktree_claims(tx._primary_worktree(root), ref)
          and not tx._implement.retained_checkout(tx, root, switching=True, exclude_task=path, prospective_ref=ref),
          "recorded feature belongs to another workflow")
    if current["ref"] != ref:
        rows = git(tx, root, "worktree", "list", "--porcelain", "-z").stdout.split(b"\0")
        check(tx, b"branch " + os.fsencode(ref) not in rows, "recorded branch is checked out elsewhere")
    return ref


def check_recovery_obstructions(tx, root, target, changed, original):
    files = {os.fsdecode(name) for name in git(tx, root, "ls-tree", "-r", "--name-only", "-z", target).stdout.split(b"\0") if name}
    incoming = files.intersection(changed)
    parents = {str(parent) for name in incoming for parent in Path(name).parents}
    ignored = git(tx, root, "ls-files", "--others", "--ignored", "--exclude-standard",
                  "--directory", "--no-empty-directory", "-z").stdout
    local = {os.fsdecode(name).rstrip("/") for name in ignored.split(b"\0") if name}
    local.update(name for name, entry in original.items() if entry[0] == "??")
    for name in local:
        check(tx, name not in incoming and name not in parents
              and not any(str(parent) in incoming for parent in Path(name).parents),
              "untracked or ignored data obstructs the recorded branch")


def restore_branch(tx, args, root, path, task, owner, current, record):
    """Return a manually paused, resumed task to its recorded receiver in place."""
    check(tx, record and record["status"] == OPEN and record["milestone_sha256"] == args.milestone_sha256
          and str(root) == bound_directory(tx, path, task)[0],
          "bound delivery checkout and a matching resumed milestone required")
    # The receiver pins the destination across supported ownership transfers.
    check(tx, owner["state"] == "ACTIVE" and owner["session_sha256"] == tx._digest_text(args.session_id)
          and (record["receiver"]["session"] == args.session_id or tx._valid_digest(owner["predecessor_sha256"])),
          "current task owner and its recorded ownership transition required")
    manual = {"id": args.checkpoint_id, "sha256": args.checkpoint_sha256,
              "source": args.session_id, "scope": args.project_scope}
    handoff(tx, task, manual, None)
    store = queue_store(tx, root, args.session_id)
    if store:
        with store.directory() as directory:
            store._milestone_read(directory)  # refuses a running heartbeat
    copy = tx._canonical_repo(args.worktree)
    check(tx, str(copy) == str(args.worktree), "use the canonical preservation checkout")
    guard_relocation(tx, root, copy, path)
    destination = recorded_destination(tx, path, task, owner, record)
    ref = recovery_target(tx, root, current, destination, args.expected_recorded_head, path)
    check(tx, args.expected_origin_ref != ref and tx.REF_RE.fullmatch(args.expected_origin_ref)
          and tx._valid_object(args.expected_origin_head)
          and git(tx, root, "show-ref", "--verify", "--hash", args.expected_origin_ref).stdout.decode().strip()
              == args.expected_origin_head
          and git(tx, copy, "rev-parse", "HEAD").stdout.decode().strip() == args.expected_origin_head,
          "original feature or preservation checkout moved")
    original = pending_files(tx, copy)
    changed = changed_paths(tx, root, args.expected_origin_head, args.expected_recorded_head)
    if any(Path(name).name in {".gitattributes", ".gitignore"} for name in changed):
        ignored = git(tx, copy, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z")
        root_ignored = git(tx, root, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z")
        check(tx, not original and not ignored.stdout and not root_ignored.stdout,
              "branch changes Git ignore or attribute rules; local file projection requires reconciliation")
    overlap = set(original) & changed
    check(tx, all(original[name][0] != "??" for name in overlap), "untracked path collides with destination")
    remaining = {name: entry for name, entry in original.items() if name not in overlap}
    plan = {"task": digest(tx, task), "owner": digest(tx, owner), "milestone": args.milestone_sha256,
            "checkpoint": manual["sha256"], "source_ref": args.expected_origin_ref, "source_head": args.expected_origin_head,
            "target_ref": ref, "target_head": args.expected_recorded_head, "root": str(root),
            "directory": tx._implement._directory(root), "copy": str(copy), "copy_directory": tx._implement._directory(copy),
            "copy_ref": relocation_checkout(tx, copy), "pending": digest(tx, original), "contents": relocation_contents(tx, copy)}
    journal = path.with_suffix(".branch-recovery.json")
    prior = branch_recovery(tx, path)
    if prior and prior["phase"] == "restored" and prior["plan"]["checkpoint"] != manual["sha256"]:
        prior = None
    check(tx, not prior or prior["plan"] == plan, "recovery evidence or preservation copy changed")
    observed = pending_files(tx, root)
    result = {"status": "restored", "branch": ref, "head": args.expected_recorded_head,
              "preservation_checkout": str(copy), "preserved_paths": len(original),
              "overlapping_paths": len(overlap)}
    if current["ref"] != ref:
        check(tx, current["ref"] == args.expected_origin_ref and current["head"] == args.expected_origin_head
              and (not prior or prior["phase"] == "prepared"), "unexpected starting feature")
        check_recovery_obstructions(tx, root, args.expected_recorded_head, changed, original)
        if not prior:
            check(tx, observed == original and relocation_contents(tx, root) == plan["contents"],
                  "preserve and verify the full working tree and index before recovery")
        elif "ready" in prior:
            check(tx, observed == remaining and relocation_contents(tx, root) == prior["ready"],
                  "prepared working tree changed before switch")
        check(tx, remaining.items() <= observed.items() <= original.items(),
              "working files or staging changed since preservation")
        # Only paths still identical to the preserved preimage are eligible. A clean
        # path on retry was already restored. Other edits, including staged edits,
        # stay in place. Git refuses directories and untracked obstructions.
        paths = sorted(overlap.intersection(observed))
        for name in paths:
            check(tx, git(tx, root, "cat-file", "-t", args.expected_origin_head + ":" + name).stdout == b"blob\n",
                  "cannot clear a path absent from the original tree")
        if not prior:
            tx._atomic_json(journal, {"phase": "prepared", "plan": plan})
        if paths:
            check(tx, pending_files(tx, copy) == original and pending_files(tx, root) == observed,
                  "preserved data changed before restoring overlapping files")
            tx._run_git(root, ("--no-replace-objects", "--literal-pathspecs", "restore",
                              "--source=" + args.expected_origin_head, "--staged", "--worktree",
                              "--pathspec-from-file=-", "--pathspec-file-nul"),
                        input=b"\0".join(os.fsencode(p) for p in paths) + b"\0")
        check(tx, pending_files(tx, root) == remaining and pending_files(tx, copy) == original
              and tx._implement._remainder(tx, root, overlap) == tx._implement._remainder(tx, copy, overlap),
              "working files or preservation copy changed before switch")
        ready = relocation_contents(tx, root)
        if prior and "ready" in prior:
            check(tx, prior["ready"] == ready, "prepared working tree changed before switch")
        else:
            tx._atomic_json(journal, {"phase": "prepared", "plan": plan, "ready": ready})
        check(tx, feature(tx, root) == current, "original branch moved during recovery")
        guard_relocation(tx, root, copy, path)
        check(tx, tx._implement._directory(root) == plan["directory"]
              and tx._implement._directory(copy) == plan["copy_directory"]
              and relocation_contents(tx, copy) == plan["contents"], "preservation identity or contents changed")
        recovery_target(tx, root, current, destination, args.expected_recorded_head, path)
        git(tx, root, "switch", "--no-overwrite-ignore", "--no-guess", "--", ref.removeprefix("refs/heads/"))
    else:
        check(tx, prior, "checkout already on recorded feature without this recovery")
    final = feature(tx, root)
    check(tx, final["ref"] == ref and final["head"] == args.expected_recorded_head
          and git(tx, root, "show-ref", "--verify", "--hash", args.expected_origin_ref).stdout.decode().strip() == args.expected_origin_head
          and relocation_checkout(tx, copy) == plan["copy_ref"]
          and git(tx, copy, "rev-parse", "HEAD").stdout.decode().strip() == args.expected_origin_head
          and pending_files(tx, root) == remaining and relocation_contents(tx, copy) == plan["contents"]
          and tx._implement._directory(root) == plan["directory"]
          and tx._implement._directory(copy) == plan["copy_directory"], "restoration postconditions changed")
    if not prior or prior["phase"] != "restored":
        tx._atomic_json(journal, {"phase": "restored", "plan": plan})
    return result


def guard_relocation(tx, source, target, path):
    primary = tx._primary_worktree(source)
    check(tx, target != primary and not target.is_relative_to(primary) and not target.is_relative_to(source)
          and not source.is_relative_to(target) and tx._common_dir(source) == tx._common_dir(target),
          "select a distinct sibling worktree in this repository")
    for checkout in (source, target):
        check(tx, not tx._managed_worktree_name(primary, checkout)
              and not tx._implement.retained_checkout(tx, checkout, switching=True, exclude_task=path),
              "checkout belongs to another workflow")
        if relocation_checkout(tx, checkout) is None:
            tx._check_git_operation(checkout)
        else:
            feature(tx, checkout)
        tx._implement._check_paths(tx, checkout, [], [])


def finish_relocation(tx, path, binding, *, before_bind=None):
    source, target = Path(binding["source"]), Path(binding["target"])
    original, temporary = binding["source_ref"], binding["target_ref"]
    head = binding["head"]
    guard_relocation(tx, source, target, path)
    for checkout, key in ((source, "source_directory"), (target, "directory")):
        check(tx, tx._implement._directory(checkout) == binding[key]
              and tx._git_text(checkout, "rev-parse", "HEAD") == head
              and relocation_contents(tx, checkout) == binding["contents"],
              "worktree identity, head, files or staging changed during relocation")
    primary = tx._primary_worktree(source)
    common = tx._common_dir(source)
    for ref in (original, temporary):
        tx._implement.assert_ref_unreserved(tx, common, ref)
        tx._implement._assert_claim_inactive(tx, source, tx._claim_path_for_ref(common, ref))
        check(tx, not tx._active_worktree_claims(primary, ref), "branch belongs to another workflow")
        check(tx, tx._git_text(source, "show-ref", "--verify", "--hash", ref) == head,
              "relocation branch moved")
    pair = relocation_checkout(tx, source), relocation_checkout(tx, target)
    if pair == (original, temporary):
        git(tx, source, "switch", "--no-overwrite-ignore", "--detach", head)
        pair = relocation_checkout(tx, source), relocation_checkout(tx, target)
    if pair == (None, temporary):
        git(tx, target, "switch", "--no-overwrite-ignore", "--no-guess", original.removeprefix("refs/heads/"))
        pair = relocation_checkout(tx, source), relocation_checkout(tx, target)
    if pair == (None, original):
        git(tx, source, "switch", "--no-overwrite-ignore", "--no-guess", temporary.removeprefix("refs/heads/"))
        pair = relocation_checkout(tx, source), relocation_checkout(tx, target)
    check(tx, pair == (temporary, original), "unexpected branch handoff state")
    for checkout in (source, target):
        check(tx, tx._git_text(checkout, "rev-parse", "HEAD") == head
              and relocation_contents(tx, checkout) == binding["contents"], "worktree changed during branch handoff")
    if before_bind:
        before_bind()
    tx._atomic_json(path.with_suffix(".destination.json"), {**binding, "state": "bound"})


def paused_family(tx, root, path, task, owner):
    """Pin immutable grants, open reservations, registered working files and actual merge stages."""
    impl = tx._implement
    hashes = []
    # A parent reauthorization can leave its existing, same-session children
    # pinned to its immediate predecessor. Carry their exact grants. Native
    # slice execution still requires a separately resumed current child.
    parent_versions = {digest(tx, owner), owner["predecessor_sha256"]}
    for grant, definition, holder in [(path, task, owner), *impl._allocations(tx, root, path)]:
        if holder["state"] == "ACTIVE":
            check(tx, holder["session_sha256"] == owner["session_sha256"]
                  and (grant == path or holder["parent_owner_sha256"] in parent_versions),
                  "finish reconciling current family ownership")
        hashes.append(digest(tx, [str(grant), definition, holder]))
        for row in sorted(grant.with_suffix(".slices").glob("*.json")):
            check(tx, tx._safe_private_file(row, grant.parent), "unsafe registered slice")
            entry = tx._load_json(row, "slice")
            impl._validate_record(tx, entry)
            check(tx, entry["task_sha256"] == digest(tx, definition), "slice grant changed")
            hashes.append(digest(tx, entry))
            if entry["state"] in {"COMMITTED", "NOOP"}:
                continue
            lane = Path(entry["identity"]["worktree"])
            check(tx, not entry["human_capture"] and lane != root and lane.resolve(strict=True) == lane
                  and impl._matches_directory(lane, entry["directory"], grant, tx._common_dir(root)),
                  "open registration must stay in its own original worktree")
            impl._check_paths(tx, lane, entry["paths"], definition["scopes"], allow_unmerged=True)
            impl._require_reservation(tx, lane, row, entry)
            identity = impl._registered(tx, lane, tx._common_dir(root))
            check(tx, identity["ref"] == entry["identity"]["ref"], "open feature changed")
            image = hashlib.sha256()
            for name in sorted(entry["paths"]):
                impl._hash_working_file(tx, lane, name, image)
            marker = tx._git_state_path(lane, "MERGE_HEAD")
            merge = tx._digest_bytes(marker.read_bytes()) if marker.is_file() and not marker.is_symlink() else None
            hashes.append(digest(tx, [identity, image.hexdigest(), merge,
                                      tx._digest_bytes(git(tx, lane, "ls-files", "--stage", "-z").stdout)]))
    return digest(tx, hashes)


def relocate_checkpoint(tx, args, caller, path, task, owner, record, prior, location):
    """Rebind a quiescent family without settling, releasing or recreating its work."""
    check(tx, args.quiescence_verified and owner["state"] == "ACTIVE"
          and digest(tx, owner) == args.expected_owner_sha256
          and owner["session_sha256"] == tx._digest_text(args.session_id)
          and (not record or record["status"] == OPEN)
          and args.milestone_sha256 == (record["milestone_sha256"] if record else None),
          "current owner and matching open task generation required")
    handoff(tx, task, {"id": args.checkpoint_id, "sha256": args.checkpoint_sha256,
                      "scope": args.project_scope, "source": args.session_id}, None)
    tx._implement._receipt(tx, caller, args.session_id, args.intent_sha256)
    target = tx._canonical_repo(args.worktree)
    check(tx, str(target) == args.worktree, "canonical sibling path required")
    retry = prior and prior.get("pause", {}).get("checkpoint") == args.checkpoint_sha256
    if retry:
        binding = prior
        check(tx, str(target) == prior["target"] and str(caller) in (prior["target"], prior["source"])
              and prior["pause"]["owner"] == args.expected_owner_sha256
              and prior["milestone"] == args.milestone_sha256
              and (prior["source_ref"], prior["head"]) == (args.expected_origin_ref, args.expected_origin_head),
              "paused transfer inputs changed")
    else:
        check(tx, not relocation_pending(prior) and str(caller) == location,
              "use the recorded checkout or finish the prepared transfer")
        guard_relocation(tx, caller, target, path)
        current, temporary = feature(tx, caller), feature(tx, target)
        dest = recorded_destination(tx, path, task, owner, record)
        check(tx, current["ref"] == dest["ref"] == args.expected_origin_ref
              and current["head"] == temporary["head"] == args.expected_origin_head
              and ancestor(tx, caller, dest["head"], current["head"]) and temporary["ref"] != current["ref"],
              "both checkouts must be at the current recorded feature tip")
        image = relocation_contents(tx, caller)
        check(tx, relocation_contents(tx, target) == image, "preserve the entire checkout and staging in the sibling")
        binding = {"task": digest(tx, task), "milestone": args.milestone_sha256,
                   "head": current["head"], "source_ref": current["ref"], "target_ref": temporary["ref"],
                   "source": str(caller), "target": str(target), "source_directory": tx._implement._directory(caller),
                   "directory": tx._implement._directory(target), "contents": image, "state": "prepared"}
    bound = binding["state"] == "bound"
    family = paused_family(tx, Path(location), path, task, owner)
    if retry:
        check(tx, binding["pause"]["family"] == family, "registered work changed since transfer preparation")

    def prepare(checksum):
        evidence = {"checkpoint": args.checkpoint_sha256, "owner": args.expected_owner_sha256,
                    "family": family, "queue": checksum,
                    "receiver_fence": str(receiver.relocation_fence) if receiver else None}
        if retry:
            check(tx, binding["pause"] == evidence, "retained family or queue changed during relocation")
        else:
            binding["pause"] = evidence
            tx._atomic_json(path.with_suffix(".destination.json"), binding)

    source_store = queue_store(tx, Path(binding["source"]), args.session_id)
    receiver = queue_store(tx, target, args.session_id) if source_store else None
    transfer = digest(tx, [binding["task"], binding["source"], str(target), args.checkpoint_sha256])
    if source_store:
        transfer_queue = source_store.relocate_paused(receiver, transfer, prepared=bool(retry),
                                                      bound=bound, prepare=prepare)
    else:
        prepare(None)
        transfer_queue = nullcontext()
    with transfer_queue:
        if not bound:
            def verify_registered_work():
                check(tx, paused_family(tx, Path(location), path, task, owner) == family,
                      "registered work changed before binding the sibling")
            finish_relocation(tx, path, binding, before_bind=verify_registered_work)
        check(tx, feature(tx, target)["ref"] == binding["source_ref"]
              and tx._git_text(target, "rev-parse", "HEAD") == binding["head"],
              "relocated feature changed")
    return {"status": "relocated_paused", "destination": str(target), "branch": binding["source_ref"],
            "head": binding["head"]}


def recover_paused_queue(tx, args):
    """Re-read a completed manual transfer. Restore only evidence of its original stop."""
    impl = tx._implement
    root = tx._canonical_repo(args.origin_root)
    with tx._repository_lock(tx._common_dir(root)):
        _, path, task, owner = impl._load_task(tx, args)
        binding = relocation_binding(tx, path, task)
        check(tx, task["schema"] == impl.TASK and binding and binding["state"] == "bound" and "pause" in binding,
              "a completed manual parent relocation is required")
        pause = binding["pause"]
        source = Path(binding["source"])
        current = feature(tx, root)
        check(tx, pause["owner"] == digest(tx, owner) == args.expected_owner_sha256 and pause["queue"]
              and str(root) == binding["target"] and impl._directory(source) == binding["source_directory"]
              and tx._common_dir(source) == tx._common_dir(root)
              and (current["ref"], current["head"]) == (binding["source_ref"], binding["head"]),
              "relocated owner, branch or directory changed")
        old = queue_store(tx, source, args.session_id)
        target = queue_store(tx, root, args.session_id)
        check(tx, old and target and str(target.relocation_fence) == pause["receiver_fence"],
              "relocated native session store required")
        transfer = digest(tx, [binding["task"], str(source), str(root), pause["checkpoint"]])

        def verify(checksum):
            check(tx, checksum == pause["queue"], "fenced predecessor differs from recorded queue")

        try:
            with old.relocate_paused(target, transfer, prepared=True, bound=True, prepare=verify, recovery=True):
                pass
        except (ValueError, OSError) as exc:
            raise tx.TransactionError("could not verify the original stopped queue", "milestone_blocked") from exc
        return {"status": "stopped_queue_verified"}


def relocate(tx, args, caller):
    """Prepare and finish the exact branch transfer, or reconcile an interrupted transfer."""
    impl = tx._implement
    path = Path(args.task)
    common = tx._common_dir(caller)
    check(tx, tx._safe_private_file(path, tx._transaction_root(common)), "unsafe relocation task")
    raw = tx._load_json(path, "task")
    check(tx, raw.get("schema") == impl.TASK and raw["origin"]["common_dir"] == str(common),
          "relocation needs the parent task")
    binding = relocation_binding(tx, path, raw)
    location, _ = bound_directory(tx, path, raw)
    task = impl._task_record(tx, Path(location), path, root_only=True)
    require_recovery_finished(tx, path)
    owner = impl._owner_record(tx, caller, path, task)
    record = load(tx, path)
    manual = (args.checkpoint_id, args.checkpoint_sha256, args.project_scope, args.expected_origin_ref,
              args.expected_origin_head)
    if any(manual):
        check(tx, all(manual), "complete manual checkpoint and feature inputs required")
        return relocate_checkpoint(tx, args, caller, path, task, owner, record, binding, location)
    check(tx, args.quiescence_verified and owner["state"] == "ACTIVE" and record and record["status"] == PAUSED
          and args.expected_owner_sha256 == digest(tx, owner) and args.milestone_sha256 == record["milestone_sha256"]
          and args.session_id == record["handoff"]["source"]
          and owner["session_sha256"] == tx._digest_text(args.session_id), "verified paused owner release required")
    data = record["delivery"]
    target = tx._canonical_repo(args.worktree)
    check(tx, str(target) == str(args.worktree) and tx._common_dir(target) == common, "invalid relocation target")
    impl._receipt(tx, caller, args.session_id, args.intent_sha256, allow_descendant_head=True)
    if binding and "pause" not in binding and binding["milestone"] == args.milestone_sha256:
        check(tx, str(target) == binding["target"] and str(caller) in (binding["source"], binding["target"]),
              "release already reserved for another destination")
    else:
        check(tx, str(caller) == location, "relocate from the recorded checkout")
        guard_relocation(tx, caller, target, path)
        current, destination = feature(tx, caller), feature(tx, target)
        check(tx, current["ref"] == data["ref"] and current["head"] == data["commit"]
              and destination["head"] == current["head"] and current["ref"] != destination["ref"],
              "both branches must be at the released commit")
        for checkout in (caller, target):
            impl._check_paths(tx, checkout, data["paths"], task["scopes"])
            clean_paths(tx, checkout, data["paths"])
        contents = relocation_contents(tx, caller)
        check(tx, relocation_contents(tx, target) == contents, "preserve and verify files and staging in the target")
        binding = {"task": digest(tx, task), "milestone": args.milestone_sha256,
                   "source": str(caller), "target": str(target), "directory": impl._directory(target),
                   "source_directory": impl._directory(caller), "source_ref": current["ref"],
                   "target_ref": destination["ref"], "head": current["head"], "contents": contents,
                   "state": "prepared"}
    verified_drafts(tx, task, data)
    handoff(tx, task, record["handoff"], args.milestone_sha256)
    for tree in data["trees"]:
        absent(tx, caller, tree)
    store = queue_store(tx, Path(binding["source"]), args.session_id)
    if store:
        snapshot = store.milestone_snapshot(args.milestone_sha256, drafts_sha256=record["handoff"].get("drafts_sha256"))
        check(tx, snapshot == record["queue"], "sealed queue changed")
        receiver = queue_store(tx, target, args.session_id)
        with receiver.directory() as fd:
            check(tx, fd is None or receiver._milestone_read(fd) is None, "target queue is occupied")
    if binding["state"] == "prepared":
        tx._atomic_json(path.with_suffix(".destination.json"), binding)
        finish_relocation(tx, path, binding)
    check(tx, feature(tx, target)["ref"] == binding["source_ref"]
          and tx._git_text(target, "rev-parse", "HEAD") == binding["head"], "relocated destination changed")
    return {**summary(tx, path), "destination": str(target), "branch": binding["source_ref"]}


def restart(tx, args, root, path, task, owner, current, record):
    check(
        tx,
        record
        and record["status"] in (PAUSED, CLAIMING, OPEN)
        and args.milestone_sha256 == record["milestone_sha256"],
        "no matching milestone release",
    )
    data, ref = record["delivery"], record["handoff"]
    check(
        tx,
        data["owner"] == args.expected_owner_sha256 and (args.session_id == ref["source"] or args.takeover),
        "explicit takeover or current owner required",
    )
    receiver = {
        "session": args.session_id,
        "intent": args.intent_sha256,
        "head": current["head"],
        "ref": current["ref"],
    }
    if record["status"] != PAUSED:
        check(
            tx,
            all(receiver[k] == record["receiver"][k] for k in ("session", "head", "ref")),
            "release already claimed by another receiver",
        )
    updated = {
        **owner,
        "session_sha256": tx._digest_text(args.session_id),
        "receipt_sha256": args.intent_sha256,
        "predecessor_sha256": args.expected_owner_sha256,
    }
    if record["status"] == OPEN:
        check(tx, updated == owner, "stale claim")
        return summary(tx, path)
    committed = record["status"] == CLAIMING and owner == {
        **updated,
        "receipt_sha256": record["receiver"]["intent"],
    }
    check(tx, digest(tx, owner) == args.expected_owner_sha256 or committed, "ownership changed")
    verified_drafts(tx, task, data)
    handoff(tx, task, ref, args.milestone_sha256)
    for tree in data["trees"]:
        absent(tx, root, tree)
    # A squash may replace the original commit. Compare the cumulative
    # delivered paths with committed objects, never the index or a message.
    if current["ref"] == data["ref"]:
        check(tx, ancestor(tx, root, data["commit"], current["head"]), "rewritten milestone branch")
    else:
        check(
            tx,
            (
                data["paths"]
                and ancestor(tx, root, data["integration_base"] or task["origin"]["head"], current["head"])
            )
            or ancestor(tx, root, data["commit"], current["head"]),
            "new branch lacks the original history or delivery evidence",
        )
    # Status alone can miss edits on a checkout with hidden index entries.
    # Apply the same index and path checks as delivery before claiming anything.
    tx._implement._check_paths(tx, root, data["paths"], task["scopes"])
    verify_result(tx, root, data, current, exact=False)
    clean_paths(tx, root, data["paths"])
    binding = relocation_binding(tx, path, task)
    relocated = binding and "pause" not in binding and binding["milestone"] == args.milestone_sha256
    if relocated:
        check(tx, current["ref"] == data["ref"] and current["head"] == data["commit"]
              and args.session_id == ref["source"], "relocated release requires the original owner and feature tip")
    store = queue_store(tx, Path(binding["source"]) if relocated else root, ref["source"])

    def claim():
        check(tx, current == feature(tx, root), "receiver moved before takeover")
        verified_drafts(tx, task, data)
        record.update(status=CLAIMING, receiver=receiver)
        save(tx, path, record)

    # Validate source history and destination availability under the queue
    # lock before fencing the sole winner. A failed preflight consumes nothing.
    if store:
        store.resume_milestone(
            record["queue"],
            args.session_id,
            args.milestone_sha256,
            before_write=claim if record["status"] == PAUSED else None,
            receiver_root=str(root),
        )
    elif record["status"] == PAUSED:
        claim()
    if record["receiver"] != receiver:
        # Complete an interrupted publication before renewing the root receipt.
        if committed:
            save(tx, path, {**record, "status": OPEN})
            return summary(tx, path)
        claim()
    check(
        tx,
        current == feature(tx, root) and tx._implement._owner_record(tx, root, path, task) == owner,
        "receiver destination or ownership changed",
    )
    if owner != updated:
        tx._atomic_json(tx._implement._owner_path(path), updated)
    save(tx, path, {**record, "status": OPEN})
    return summary(tx, path)


def dispatch(tx, args):
    impl = tx._implement
    root = tx._canonical_repo(args.origin_root)
    action = args.action.removeprefix("implement-")
    try:
        with tx._repository_lock(tx._common_dir(root)):
            if action == "relocate":
                return relocate(tx, args, root)
            _, path, task, owner = impl._load_task(tx, args, allow_foreign_owner=action == "restart")
            if action != "restore-branch":
                require_recovery_finished(tx, path)
            binding = relocation_binding(tx, path, task)
            check(tx, not relocation_pending(binding), "finish the prepared relocation first")
            check(
                tx,
                task["schema"] == impl.TASK and args.quiescence_verified,
                "parent task and verified quiescence required",
            )
            record = load(tx, path)
            current = feature(tx, root)
            impl._receipt(tx, root, args.session_id, args.intent_sha256,
                          allow_descendant_head=action not in {"restart", "restore-branch"})
            if action != "restart":
                check(tx, digest(tx, owner) == args.expected_owner_sha256, "task owner changed")
            handler = {
                "baseline": baseline,
                "deliver": deliver,
                "retire": retire,
                "release": release,
                "restart": restart,
                "restore-branch": restore_branch,
            }[action]
            return handler(tx, args, root, path, task, owner, current, record)
    except (ValueError, KeyError, OSError, ImportError, TypeError) as exc:
        raise tx.TransactionError("unsafe or inconsistent milestone evidence", "milestone_blocked") from exc
