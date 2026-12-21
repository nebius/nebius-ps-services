"""Portable criterion-level evidence for Implement completion."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

DIGEST = re.compile(r"[0-9a-f]{64}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def scope_digest(objective, scope):
    return sha(json.dumps([objective, scope], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())


def current_integration(root, ref, candidate):
    """Read one local integration ref under the Stop deadline."""
    if (not isinstance(ref, str) or not ref.startswith(("refs/heads/", "worktrees/")) and ref != "main-worktree/HEAD"
            or ref.startswith("worktrees/") and not re.fullmatch(r"worktrees/[^/]+/HEAD", ref)
            or any(c in ref for c in ("..", "@{", "~", "^", ":", "?", "*", "[", "\\"))):
        return False
    try:
        result = subprocess.run(["git", "--no-replace-objects", "-C", str(root), "rev-parse", "--verify",
                                 "--end-of-options", ref + "^{commit}"], capture_output=True, timeout=1,
                                env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False
    return result.returncode == 0 and result.stdout.decode("ascii").strip() == candidate


def remaining_work(catalog, rows, *, limit):
    """Project the full inventory and current dispositions into bounded next work."""
    by_id = {r["id"]: r for r in rows}
    gaps = set(catalog["unresolved"])
    actions = {"task": "IMPLEMENT", "plan": "CREATE_PLAN", "lead": "LEAD_ACTION"}
    counts, next_work, external = {}, [], []
    for criterion in catalog["criteria"]:
        key = criterion["id"]
        row = by_id.get(key, {})
        if row.get("disposition") == "external":
            action = "EXTERNAL_HOLD"
        elif key in gaps:
            action = catalog.get("gap_actions", {}).get(key, "RECONCILE_SPECS")
        elif row.get("disposition") == "verified":
            action = "VERIFIED"
        else:
            action = actions.get(row.get("disposition"), "ASSESS_IMPLEMENTATION")
        counts[action] = counts.get(action, 0) + 1
        pending = external if action == "EXTERNAL_HOLD" else next_work
        if action != "VERIFIED" and len(pending) < limit:
            pending.append({"id": key, "action": action, "next_action_ref": row.get("next_action_ref")})
    return {"total": len(catalog["criteria"]), "counts": counts, "next": (next_work + external)[:limit]}


def validate(packet, *, plan=None, grant_plan=None, objective=None, basis=None, candidate=None, scope=None):
    require(isinstance(packet, dict) and packet.get("schema") == "implement/acceptance-v1",
            "missing objective acceptance receipt")
    raw = packet.get("catalog")
    require(isinstance(raw, str), "missing reviewed catalog")
    catalog = json.loads(raw)
    require(isinstance(catalog, dict) and catalog.get("schema") == "implement/design-review-v2"
            and catalog.get("unresolved") == [], "objective has unresolved design obligations")
    for field in ("objective_sha256", "review_sha256", "snapshot_sha256"):
        require(isinstance(catalog.get(field), str) and DIGEST.fullmatch(catalog[field]), "invalid design identity")
    require(isinstance(packet.get("plan_sha256"), str) and DIGEST.fullmatch(packet["plan_sha256"])
            and isinstance(packet.get("candidate"), str) and COMMIT.fullmatch(packet["candidate"]),
            "missing plan or candidate identity")
    original_plan = packet.get("grant_plan_sha256", packet["plan_sha256"])
    require(isinstance(original_plan, str) and DIGEST.fullmatch(original_plan), "invalid original plan identity")
    for expected, actual in ((plan, packet["plan_sha256"]), (grant_plan, original_plan), (objective, catalog["objective_sha256"]),
                             (basis, sha(raw.encode())), (candidate, packet["candidate"]), (scope, packet.get("scope"))):
        require(expected is None or expected == actual, "acceptance belongs to a different objective or candidate")
    definitions = catalog.get("criteria")
    require(isinstance(definitions, list) and definitions, "empty acceptance catalog")
    pins = {}
    for row in definitions:
        require(isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"] not in pins
                and isinstance(row.get("definition_sha256"), str) and DIGEST.fullmatch(row["definition_sha256"]),
                "invalid catalog criterion")
        pins[row["id"]] = row["definition_sha256"]
    verified = {}
    checks = packet.get("checks")
    require(isinstance(checks, list) and checks, "missing independent acceptance checks")
    for check in checks:
        require(isinstance(check, dict) and check.get("result") == "passed"
                and check.get("candidate") == packet["candidate"] and all(
                    isinstance(check.get(k), str) and check[k].strip()
                    for k in ("method", "observed", "reviewer", "boundary")
                ), "failed, stale or incomplete acceptance check")
        claimed = check.get("criterion_pins")
        require(isinstance(claimed, dict) and claimed and all(k in pins and pins[k] == v
                for k, v in claimed.items()), "check uses stale or unknown criterion definitions")
        verified.update(claimed)
    require(verified == pins, "independent checks omitted an authorized criterion")
    return catalog


def check_candidate(root, packet, catalog):
    """Rebuild discoverable obligations from the exact delivered Git tree."""
    require(isinstance(packet.get("scope"), str) and (packet["scope"] == "." or
            all(p not in {"", ".", ".."} for p in packet["scope"].split("/"))), "invalid project scope")
    prefix = "" if packet["scope"] == "." else packet["scope"] + "/"
    spec, documents = {}, {}
    git = ["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(root)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    def read_git(*args):
        try:
            return subprocess.check_output([*git, *args], timeout=15, env=env, stderr=subprocess.DEVNULL)
        except subprocess.SubprocessError as error:
            raise ValueError("unable to inspect the integrated Git candidate") from error
    require(read_git("cat-file", "-t", packet["candidate"]).strip() == b"commit", "expected a Git commit candidate")
    names = {prefix + "docs/" + kind + ".md": kind for kind in ("requirements", "design")}
    expected = catalog.get("specification")
    require(isinstance(expected, dict), "missing frozen specification")
    for key in expected:
        if key not in {"requirements", "design"}:
            require(key.startswith("path:") and all(p not in {"", ".", ".."} for p in key[5:].split("/")),
                    "invalid supplemental design source")
            name = prefix + key[5:]
            require(name not in names, "duplicate specification source")
            names[name] = key
    tree = read_git("ls-tree", "--full-tree", "-z", packet["candidate"], "--", *names)
    for item in tree.split(b"\0"):
        if not item:
            continue
        meta, path = item.split(b"\t", 1)
        mode, kind, oid = meta.split()
        require(mode in {b"100644", b"100755"} and kind == b"blob", "unsafe candidate specification")
        name = names[path.decode()]
        size = int(read_git("cat-file", "-s", oid))
        limit = 8 if name.startswith("path:") else 2
        require(size <= limit * 1024 * 1024, "oversized candidate specification")
        data = read_git("cat-file", "blob", oid)
        if name in {"requirements", "design"}:
            documents[name] = data
        spec[name] = sha(data)
    require(expected == spec, "candidate specifications differ from accepted catalog")
    selected = catalog["scope"]
    require(packet["scope"] == selected.get("project_scope", "."), "acceptance refers to another project scope")
    mode = selected["mode"]
    require(mode in {"maintenance", "selected", "design"}, "invalid objective scope")
    if mode != "design":
        require(selected.get("objective_sha256") == catalog["objective_sha256"] and selected.get("authority_ref"),
                "bounded objective lacks its authorization")
    if mode == "maintenance":
        return
    scripts = Path(__file__).resolve().parents[3] / "maintain-project-specs/scripts"
    require((scripts / "project_specs_lib/contracts.py").is_file(), "canonical specification reader unavailable")
    for name, module in tuple(sys.modules.items()):
        if name == "project_specs_lib" or name.startswith("project_specs_lib."):
            require(Path(getattr(module, "__file__", "")).resolve().is_relative_to(scripts),
                    "conflicting canonical specification reader")
    sys.path.insert(0, str(scripts))
    try:
        from project_specs_lib.contracts import inspect_pair_bytes
        from project_specs_lib.coverage import design_source_path, objective_index, readiness_gaps
        pair = inspect_pair_bytes(documents.get("requirements"), documents.get("design"))
    finally:
        sys.path.remove(str(scripts))
    require(all(pair[k].get("managed") for k in ("requirements", "design")), "canonical pair is incomplete")
    if "source_root" in selected or "source_inventory" in catalog:
        require("source_inventory" in catalog and "source_root" in selected, "missing granted design source inventory")
        inventory = catalog["source_inventory"]
        require(mode == "design" and isinstance(inventory, dict), "invalid design source inventory")
        source_root = inventory.get("root")
        require(source_root == selected["source_root"] and isinstance(source_root, str) and (source_root == "." or all(
            p not in {"", ".", ".."} for p in source_root.split("/"))), "invalid design source root")
        paths = inventory.get("paths")
        require(isinstance(paths, list) and all(isinstance(p, str) for p in paths), "invalid design source paths")
        reviewed = set(paths)
        folder = prefix + (source_root + "/" if source_root != "." else "")
        tree = read_git("ls-tree", "--full-tree", "-r", "-z", packet["candidate"], "--", *([folder] if folder else []))
        for item in filter(None, tree.split(b"\0")):
            meta, name = item.split(b"\t", 1)
            if meta.split()[0] in {b"100644", b"100755"}:
                path = os.fsdecode(name).removeprefix(folder)
                require(not design_source_path(path, source_root) or path in reviewed,
                        "candidate adds a design source requiring review: " + path)
    index = objective_index(pair, selected["records"] if mode == "selected" else None)
    gaps = readiness_gaps(pair)
    pins = {r["id"]: r["definition_sha256"] for r in catalog["criteria"]}
    if mode == "selected" and not index:
        from project_specs_lib.contracts import canonical_digest
        require(pins.get("objective.retired") == canonical_digest(["verify retirement", sorted(selected["records"])]),
                "objective retirement requires current evidence")
    for key, entry in index.items():
        require(key not in gaps, f"{key} has unresolved canonical coverage")
        definitions = dict(entry["checks"])
        if entry["entire_record"]:
            definitions[key] = entry["record"]["contract_sha256"]
        for criterion, definition in definitions.items():
            require(pins.get(criterion) == definition, "catalog omitted or changed canonical obligation " + criterion)
