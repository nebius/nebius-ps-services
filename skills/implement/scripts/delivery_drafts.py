"""Preserve reviewed nonsecret drafts. The manifest is evidence, never a queue."""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

LIMIT = 64 * 1024 * 1024
MAX_RESTORED_BYTES = 64 * 1024 * 1024
DIGEST = re.compile(r"[0-9a-f]{64}")
OBJECT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
FIELDS = {"objective", "design", "steps", "dependencies", "tests", "acceptance",
          "evidence", "budget", "owner", "decision", "disposition", "inputs"}
PENDING = {"ready", "blocked"}


def checkpoint_support():
    spec = importlib.util.spec_from_file_location("draft_checkpoint", Path(__file__).resolve().with_name("checkpoint.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def require(condition, message="invalid draft evidence"):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def git(root, *args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "--no-replace-objects", "--literal-pathspecs",
         "-C", str(root), *args], stderr=subprocess.DEVNULL, timeout=30,
    )


def relative(name):
    require(isinstance(name, str) and name and all(part not in ("", ".", "..", ".git")
            for part in name.split("/")) and not any(ord(c) < 32 for c in name)
            and "\\" not in name, "invalid relative draft path")
    return name


def private_dir(path):
    require(path.is_absolute() and path.resolve(strict=True) == path, "unsafe draft directory")
    s = path.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and not s.st_mode & 0o077,
            "draft directory must be private")
    return path


def read_file(path, *, private=True):
    require(path.resolve(strict=True) == path, "linked draft input")
    fd = os.open(path, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                and before.st_nlink == 1 and not before.st_mode & (0o077 if private else 0o022)
                and before.st_size <= LIMIT, "unsafe draft file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(LIMIT + 1)
        after = path.lstat()
        require(len(data) == before.st_size and os.path.samestat(before, after)
                and before.st_ctime_ns == after.st_ctime_ns, "draft changed during read")
        return data, stat.S_IMODE(before.st_mode)
    finally:
        os.close(fd)


def packet_path(directory, key):
    require(isinstance(key, str) and DIGEST.fullmatch(key))
    return private_dir(directory) / ("drafts-" + key + ".json")


def check_plan(plan):
    require(isinstance(plan, dict) and set(plan) == FIELDS
            and all(isinstance(plan[k], str) and plan[k].strip() for k in FIELDS - {"inputs"})
            and plan["disposition"] in PENDING | {"integrated", "superseded"}
            and isinstance(plan["inputs"], list) and plan["inputs"], "incomplete draft plan")
    for name in plan["inputs"]:
        relative(name)


def validate(manifest, identity, task=None, candidate=None):
    require(set(manifest) == {"schema", "identity", "task", "candidate", "plans", "entries", "blobs", "bases"}
            and manifest["schema"] == "implement-drafts/v1" and manifest["identity"] == identity
            and DIGEST.fullmatch(manifest["task"]) and OBJECT.fullmatch(manifest["candidate"])
            and (task is None or manifest["task"] == task)
            and (candidate is None or manifest["candidate"] == candidate), "draft binding changed")
    plans, entries = manifest["plans"], manifest["entries"]
    require(isinstance(plans, dict) and plans and isinstance(entries, list) and entries
            and set(plans) == set(manifest["bases"]) == {e["plan"] for e in entries},
            "incomplete review coverage")
    for name, plan in plans.items():
        require(re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", name) and DIGEST.fullmatch(manifest["bases"][name]))
        check_plan(plan)
    origins = set()
    for e in entries:
        require(set(e) == {"root", "path", "plan", "head", "index", "sha256", "mode", "layer"}
                and Path(e["root"]).is_absolute() and OBJECT.fullmatch(e["head"])
                and isinstance(e["index"], str) and e["layer"] in {"working", "index"}
                and type(e["mode"]) is int and 0 <= e["mode"] <= 0o777
                and not e["mode"] & 0o022 and DIGEST.fullmatch(e["sha256"]))
        origin = e["root"], relative(e["path"]), e["layer"], e["head"], e["sha256"], e["mode"], e["index"]
        require(origin not in origins, "duplicate draft origin")
        origins.add(origin)
    require(set(manifest["blobs"]) == {e["sha256"] for e in entries}, "draft bytes missing")
    sizes = {}
    for key, data in manifest["blobs"].items():
        content = base64.b64decode(data, validate=True)
        require(sha(content) == key, "draft payload changed")
        sizes[key] = len(content)
    require(sum(sizes[e["sha256"]] for e in entries) <= MAX_RESTORED_BYTES,
            "draft restoration exceeds limit")


def reconstruct(manifest, target):
    """Each origin gets a separate fresh directory, including same-path conflicts."""
    private_dir(target.parent)
    target.mkdir(mode=0o700)
    for ordinal, entry in enumerate(manifest["entries"]):
        # Ordinals avoid checkout aliases and never materialize repository paths.
        path = target / str(ordinal)
        with path.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(base64.b64decode(manifest["blobs"][entry["sha256"]], validate=True))
        require(sha(read_file(path)[0]) == entry["sha256"], "draft restoration failed")
    index = target / "review.json"
    review = canonical({k: v for k, v in manifest.items() if k != "blobs"})
    with index.open("xb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(review)
    require(read_file(index)[0] == review, "review restoration failed")


def verify(directory, key, identity, task=None, candidate=None, *, restore=None):
    raw = read_file(packet_path(directory, key))[0]
    require(sha(raw) == key, "draft archive changed")
    manifest = json.loads(raw)
    validate(manifest, identity, task, candidate)
    if restore is None:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            reconstruct(manifest, Path(tmp) / "restored")
    else:
        reconstruct(manifest, restore)
    return manifest


def basis(project, candidate, plan):
    check_plan(plan)
    return sha(git(project, "ls-tree", "-rz", candidate, "--", *sorted(plan["inputs"])))


def prepare(directory, identity, project, request):
    require(set(request) - {"previous"} == {"task", "candidate", "plans", "sources", "reviewed_nonsecret"}
            and request["reviewed_nonsecret"] is True and OBJECT.fullmatch(request["candidate"])
            and DIGEST.fullmatch(request["task"]), "lead review required")
    plans = request["plans"]
    manifest = dict(schema="implement-drafts/v1", identity=identity, task=request["task"],
                    candidate=request["candidate"], plans=plans, entries=[], blobs={},
                    bases={k: basis(project, request["candidate"], plan) for k, plan in plans.items()})
    total = 0
    if "previous" in request:
        prior = verify(directory, request["previous"], identity, request["task"])
        for entry in prior["entries"]:
            if prior["plans"][entry["plan"]]["disposition"] in PENDING:
                require(entry["plan"] in plans, "review every prior pending item")
                manifest["entries"].append(entry)
                key = entry["sha256"]
                if key not in manifest["blobs"]:
                    manifest["blobs"][key] = prior["blobs"][key]
                    total += len(base64.b64decode(prior["blobs"][key], validate=True))
    for source in request["sources"]:
        require(set(source) == {"root", "path", "plan", "head", "sha256", "index"})
        root = Path(source["root"])
        name = relative(source["path"])
        common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
        require(str(Path(common).resolve()) == identity["common_dir"]
                and git(root, "rev-parse", "--show-toplevel").decode().strip() == str(root)
                and git(root, "rev-parse", "HEAD").decode().strip() == source["head"], "draft origin changed")
        path = Path(identity["scope"]) / name
        data, mode = read_file(root / path, private=False)
        require(sha(data) == source["sha256"], "reviewed draft changed")
        row = git(root, "ls-files", "--stage", "-z", "--", str(path))
        index = row.split(b"\t", 1)[0].decode()
        require(index == source["index"] and (not row or
                (row.count(b"\0") == 1 and re.fullmatch(r"100(644|755) [0-9a-f]{40,64} 0", index))),
                "unresolved index or changed draft")
        layers = [("working", data, mode)]
        if index:
            git_mode, oid, _ = index.split()
            require(int(git(root, "cat-file", "-s", oid)) <= LIMIT, "oversized index")
            staged = git(root, "cat-file", "blob", oid)
            if staged != data or int(git_mode, 8) & 0o777 != mode:
                layers.append(("index", staged, int(git_mode, 8) & 0o777))
        for layer, content, permissions in layers:
            key = sha(content)
            if key not in manifest["blobs"]:
                total += len(content)
                require(total <= LIMIT, "draft archive exceeds limit")
                manifest["blobs"][key] = base64.b64encode(content).decode()
            entry = {**source, "layer": layer, "sha256": key, "mode": permissions}
            if entry not in manifest["entries"]:
                manifest["entries"].append(entry)
    validate(manifest, identity)
    raw = canonical(manifest)
    require(len(raw) <= LIMIT, "draft archive exceeds limit")
    key = sha(raw)
    path = packet_path(directory, key)
    checkpoint = checkpoint_support()
    # Serialize publishers with checkpoint saves. A crash after rename leaves
    # exactly one link, and retries verify an existing packet without replacing it.
    with checkpoint.locked(directory):
        if not os.path.lexists(path):
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
                try:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                    os.replace(stream.name, path)
                finally:
                    Path(stream.name).unlink(missing_ok=True)
        checkpoint.sync_directory(directory)
    verify(directory, key, identity, request["task"], request["candidate"])
    return key


def pending_entries(manifest):
    return {canonical(entry) for entry in manifest["entries"]
            if manifest["plans"][entry["plan"]]["disposition"] in PENDING}


def assess(manifest, project, head):
    return {name: plan["disposition"] if basis(project, head, plan) == manifest["bases"][name]
            else "review" for name, plan in manifest["plans"].items()}


def main():
    checkpoint = checkpoint_support()

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-home", type=Path, required=True)
    parser.add_argument("--project-root", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare", type=Path)
    action.add_argument("--verify")
    parser.add_argument("--restore", type=Path)
    args = parser.parse_args()
    start = time.monotonic()
    identity = checkpoint.git_identity(args.project_root)
    directory = checkpoint.bucket(args.agent_home, identity, bool(args.prepare))
    key = args.verify
    if args.prepare:
        key = prepare(directory, identity, args.project_root, json.loads(read_file(args.prepare)[0]))
    manifest = verify(directory, key, identity, restore=args.restore)
    head = git(args.project_root, "rev-parse", "HEAD").decode().strip()
    print(json.dumps(dict(drafts_sha256=key, entries=len(manifest["entries"]), blobs=len(manifest["blobs"]),
                          candidate=manifest["candidate"], head=head, plans=assess(manifest, args.project_root, head),
                          seconds=round(time.monotonic() - start, 3)), sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        raise SystemExit("Draft review failed. Check private inputs and retained evidence.") from exc
