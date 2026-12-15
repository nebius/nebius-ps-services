"""Protected milestone operations of the Implement commit owner.

Under the repository lock, Git owns delivered content, the task owns authority
and the milestone journal fences transitions. The lead owns acceptance and
job quiescence. Never infer those from Git status.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re

ACTIONS = ("baseline", "deliver", "retire", "release", "restart")
SCHEMA = "commit-transaction.implement-milestone.v1"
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
    elif action == "retire":
        parser.add_argument("--worktree", required=True)
        parser.add_argument("--milestone-sha256", required=True)
    elif action == "deliver":
        parser.add_argument("--reconcile-unapplied", action="store_true")
        parser.add_argument("--expected-origin-ref", required=True)
        parser.add_argument("--expected-origin-head", required=True)
        parser.add_argument("--accepted-commit", required=True)
        parser.add_argument("--reviewed-tree", required=True)
        parser.add_argument("--verification-sha256", required=True)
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


def load(tx, path):
    journal = path.with_suffix(".milestone.json")
    if not journal.exists() and not journal.is_symlink():
        return None
    check(tx, tx._safe_private_file(journal, path.parent), "unsafe milestone journal")
    record = tx._load_json(journal, "milestone")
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
    check(tx, len(tx._stable_json(record)) <= tx.MAX_JSON_BYTES, "milestone journal too large")
    tx._atomic_json(path.with_suffix(".milestone.json"), record)


def summary(tx, path):
    record = load(tx, path)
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
    if "receiver" in record:
        result["base"] = record["receiver"]["head"]
    return result


def require_open(tx, path):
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
                check(tx, refs.setdefault(identity["ref"], location) == location, "slice branch reused")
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


def baseline(tx, args, root, path, task, owner, current, record):
    require_open(tx, path)
    lane = tx._canonical_repo(args.worktree)
    check(
        tx,
        str(lane) == args.worktree and not lane.is_relative_to(root) and not root.is_relative_to(lane),
        "baseline must be an independent worktree",
    )
    identity = feature(tx, lane)
    source = record["receiver"] if record else task["origin"]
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
    previous = baseline_binding(tx, path, owner, record)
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
    refs[binding["ref"]] = (binding["path"], binding["directory"])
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
        check(
            tx,
            identity["common_dir"] == str(tx._common_dir(root))
            and ref not in {t["ref"] for t in trees}
            and refs.get(ref) == (location, tx._implement._directory(lane)),
            "lane must be registered or the promoted baseline",
        )
        if location == binding["path"]:
            check(tx, identity["head"] == target, "promote the exact reviewed baseline before delivery")
        check(tx, ancestor(tx, root, identity["head"], target), "lane is not integrated")
        trees.append(
            {"path": location, "ref": ref, "head": identity["head"], "directory": tx._implement._directory(lane)}
        )
    for ref, (location, _) in refs.items():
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
        check(tx, tx._safe_private_file(previous, path.parent), "missing previous release")
        prior = tx._load_json(previous, "previous release")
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


def deliver(tx, args, root, path, task, owner, current, record):
    previous = record["delivery"] if record else {}
    initial = not record or record["status"] == OPEN
    target = args.accepted_commit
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
        ref = record["receiver"]["ref"] if record else task["origin"]["ref"]
        source = record["receiver"]["head"] if record else task["origin"]["head"]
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
        binding = baseline_binding(tx, path, owner, record)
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
            "settled": settled,
            "trees": trees,
            "changed": changed,
            "paths": paths,
            "postimages": postimages(tx, root, target, paths),
            "remainder": tx._implement._remainder(tx, root, changed),
            "previous": record["milestone_sha256"] if record else None,
        }
        if record:
            tx._atomic_json(path.with_suffix(".previous.json"), record)
        record = {"schema": SCHEMA, "delivery": data, "status": MOVING, "milestone_sha256": digest(tx, data)}
        largest = {**record, "retirement": {tree["ref"]: "deleting" for tree in trees}}
        check(tx, len(tx._stable_json(largest)) + 4096 < tx.MAX_JSON_BYTES, "milestone exceeds journal bound")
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
        and args.worktree == [t["path"] for t in data["trees"]],
        "changed delivery request",
    )
    if args.reconcile_unapplied:
        return reconcile_unapplied(tx, root, path, current, record)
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
        and metadata.get("milestone_sha256") == key,
        "unverified or unrelated handoff",
    )


def queue_store(tx, root, session):
    if os.environ.get("SKILLS_AGENT", "codex") != "codex":
        return None
    support = tx._load_skill_support("implement-heartbeat", tx.__file__, "commit/scripts/commit_transaction.py")
    return support["implement_heartbeat_state"].Store(tx._codex_home(), str(root), session)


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
    handoff(tx, task, ref, key)
    store = queue_store(tx, root, args.session_id)
    try:
        queue = store.milestone_snapshot(key, require_complete=args.completed) if store else None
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
    store = queue_store(tx, root, ref["source"])

    def claim():
        check(tx, current == feature(tx, root), "receiver moved before takeover")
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
            _, path, task, owner = impl._load_task(tx, args, allow_foreign_owner=action == "restart")
            check(
                tx,
                task["schema"] == impl.TASK and args.quiescence_verified,
                "parent task and verified quiescence required",
            )
            record = load(tx, path)
            current = feature(tx, root)
            impl._receipt(tx, root, args.session_id, args.intent_sha256, allow_descendant_head=action != "restart")
            if action != "restart":
                check(tx, digest(tx, owner) == args.expected_owner_sha256, "task owner changed")
            handler = {
                "baseline": baseline,
                "deliver": deliver,
                "retire": retire,
                "release": release,
                "restart": restart,
            }[action]
            return handler(tx, args, root, path, task, owner, current, record)
    except (ValueError, KeyError, OSError, ImportError, TypeError) as exc:
        raise tx.TransactionError("unsafe or inconsistent milestone evidence", "milestone_blocked") from exc
