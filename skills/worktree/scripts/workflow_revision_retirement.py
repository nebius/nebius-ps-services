"""Archive exact superseded revision candidates before admitting a fresh wave.

Recovery bytes are private, immutable diagnostics, never implementation results.
No caller chooses a cleanup path and no physical claim is released on inference.
"""

import base64
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import stat
import subprocess
import time
import uuid

import workflow_execution as engine
from workflow_state import digest, directory, read, write

MAX_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE = 192 * 1024 * 1024
MAX_FILES = 10000
SUCCESSOR = "protected-successor-v1"
SUCCESSOR_LIMITS = {"attempts": 8, "stored_bytes": 32 * 1024**3,
                    "allocated_bytes": 32 * 1024**3, "entries": 800_000}
SUCCESSOR_PHASES = ("capture", "pre-recovery", "post-recovery")


class ArchiveIneligible(Exception):
    """Copying is inappropriate; exact ownership still requires separate proof."""


def _fail(message):
    raise engine.ExecutionError("RETIREMENT_REQUIRED", message)


def _bytes(path, limit=MAX_BYTES):
    engine._reject_symlink_components(path, "retained candidate")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(descriptor)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_uid != os.getuid()):
            _fail("candidate archive requires bounded, owned, single-link regular files")
        if before.st_size > limit:
            raise ArchiveIneligible("archive_bytes")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            value = handle.read(limit + 1)
        after = os.fstat(descriptor)
        def identity(value):
            return (value.st_dev, value.st_ino, value.st_mode, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
        if (len(value) > limit or identity(before) != identity(after)
                or identity(after) != identity(path.lstat())):
            _fail("candidate changed during archive observation")
        return value
    finally:
        os.close(descriptor)


def _encoded(value):
    return base64.b64encode(value).decode("ascii")


def _git_bytes(repo, *arguments, input_data=None, limit=None, on_stdout=None, timeout=120):
    """Bound Git output and time while keeping its exact process group owned."""
    from workflow_process import OwnedProcessGroup, ProcessCleanupError
    group = OwnedProcessGroup()
    limit = MAX_BYTES if limit is None else limit
    process = None
    try:
        process = subprocess.Popen(["git", *arguments], cwd=repo, env=engine.git_environment(repo),
                                   stdin=subprocess.PIPE if input_data else subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, process_group=group.id)
        deadline = time.monotonic() + timeout
        output = bytearray()
        count = 0
        offset = 0
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            if input_data:
                os.set_blocking(process.stdin.fileno(), False)
                selector.register(process.stdin, selectors.EVENT_WRITE)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _fail("candidate archive Git observation timed out")
                for key, _ in selector.select(remaining):
                    if key.fileobj is process.stdin:
                        try:
                            offset += os.write(process.stdin.fileno(), input_data[offset:offset + 65536])
                        except BlockingIOError:
                            continue
                        except BrokenPipeError:
                            # Some read-only Git commands consume only a header.
                            offset = len(input_data)
                        if offset == len(input_data):
                            selector.unregister(process.stdin)
                            process.stdin.close()
                        continue
                    chunk = os.read(process.stdout.fileno(), min(65536, limit + 1 - count))
                    if not chunk:
                        selector.unregister(process.stdout)
                        continue
                    count += len(chunk)
                    if count > limit:
                        raise ArchiveIneligible("archive_git_bytes")
                    if on_stdout is None:
                        output.extend(chunk)
                    else:
                        on_stdout(chunk)
        if process.wait(timeout=max(.001, deadline - time.monotonic())) != 0:
            _fail("candidate archive Git observation failed")
        return bytes(output)
    finally:
        failures = []
        for action in ([lambda: group.close(grace=0)] +
                       ([lambda: process.wait(timeout=5), process.stdout.close] if process else []) +
                       ([process.stdin.close] if process and process.stdin else []) +
                       [group.verify_absent]):
            try:
                action()
            except BaseException as error:
                failures.append(error)
        if failures:
            raise ProcessCleanupError("candidate archive Git cleanup is unproven") from failures[-1]


def _index_objects(worktree):
    """Preserve index and resolve-undo blobs that a branch bundle cannot contain."""
    from workflow_security import contains_sensitive
    if _git_bytes(worktree, "rev-parse", "--shared-index-path").strip():
        _fail("split index requires its existing owner; candidate remains retained")
    rows = _git_bytes(worktree, "ls-files", "--stage", "--resolve-undo", "-z").split(b"\0")
    if len(rows) > MAX_FILES * 4 + 1:
        raise ArchiveIneligible("archive_entries")
    identities = set()
    for row in filter(None, rows):
        metadata = row.split(b"\t", 1)[0].split()
        if (len(metadata) != 3 or metadata[0] not in {b"100644", b"100755", b"120000"}
                or metadata[2] not in {b"0", b"1", b"2", b"3"}):
            _fail("unsupported candidate index entry remains retained")
        oid = metadata[1].decode("ascii")
        if engine.SHA_RE.fullmatch(oid) is None:
            _fail("candidate index object identity is invalid")
        identities.add(oid)
    ordered = sorted(identities)
    raw = _git_bytes(worktree, "cat-file", "--batch", input_data="".join(oid + "\n" for oid in ordered).encode())
    objects = {}
    offset = 0
    for oid in ordered:
        end = raw.find(b"\n", offset)
        fields = raw[offset:end].split()
        if end < 0 or len(fields) != 3 or fields[:2] != [oid.encode(), b"blob"] or not fields[2].isdigit():
            _fail("candidate index object cannot be archived")
        size = int(fields[2])
        start = end + 1
        content = raw[start:start + size]
        algorithm = "sha1" if len(oid) == 40 else "sha256"
        if (size > MAX_BYTES or len(content) != size or raw[start + size:start + size + 1] != b"\n"
                or hashlib.new(algorithm, b"blob " + str(size).encode() + b"\0" + content).hexdigest() != oid):
            _fail("candidate index object content changed")
        if contains_sensitive(content.decode("utf-8", errors="replace")):
            raise ArchiveIneligible("sensitive_content")
        objects[oid] = _encoded(content)
        offset = start + size + 1
    if offset != len(raw):
        _fail("candidate index object stream has unexpected trailing content")
    return objects


def _snapshot(worktree):
    entries = {}
    total = 0
    def visit(parent):
        nonlocal total
        # Stream enumeration so the entry bound also bounds discovery memory.
        with os.scandir(parent) as children:
            for entry in children:
                path = Path(entry.path)
                name = path.relative_to(worktree).as_posix()
                if name == ".git":
                    continue
                if path.name == ".git":
                    _fail("nested Git prevents candidate retirement")
                if len(entries) >= MAX_FILES:
                    raise ArchiveIneligible("archive_entries")
                from workflow_security import contains_sensitive
                if contains_sensitive(name):
                    raise ArchiveIneligible("sensitive_content")
                metadata = path.lstat()
                mode = stat.S_IMODE(metadata.st_mode)
                if stat.S_ISLNK(metadata.st_mode):
                    target = os.readlink(path)
                    if contains_sensitive(target):
                        raise ArchiveIneligible("sensitive_content")
                    entries[name] = {"type": "symlink", "target": target, "mode": mode}
                elif stat.S_ISDIR(metadata.st_mode):
                    engine._reject_symlink_components(path, "retained candidate directory")
                    entries[name] = {"type": "directory", "mode": mode}
                    visit(path)
                elif stat.S_ISREG(metadata.st_mode):
                    content = _bytes(path, MAX_BYTES - total)
                    if contains_sensitive(content.decode("utf-8", errors="replace")):
                        raise ArchiveIneligible("sensitive_content")
                    total += len(content)
                    entries[name] = {"type": "file", "content": _encoded(content), "mode": mode}
                else:
                    _fail("special file prevents candidate retirement")
    visit(worktree)
    if _git_bytes(worktree, "ls-files", "--unmerged"):
        _fail("unmerged index prevents candidate retirement")
    index = Path(engine.git(worktree, ["rev-parse", "--git-path", "index"], "locate candidate index"))
    if not index.is_absolute():
        index = worktree / index
    patch = _git_bytes(worktree, "diff", "--cached", "--binary", "--full-index",
                       "--no-ext-diff", "--no-textconv", "--no-renames", "HEAD")
    from workflow_security import contains_sensitive
    if contains_sensitive(patch.decode("utf-8", errors="replace")):
        raise ArchiveIneligible("sensitive_content")
    objects = _index_objects(worktree)
    return {"files": entries, "index": _encoded(_bytes(index)), "index_objects": objects,
            "staged_patch": _encoded(patch),
            "head": engine.head(worktree)}


def _save_snapshot(path, value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    if len(raw) > MAX_ARCHIVE:
        raise ArchiveIneligible("archive_storage")
    with directory(path.parent, create=True) as parent:
        temporary = ".snapshot-" + uuid.uuid4().hex
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=parent)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.link(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            os.fsync(parent)
        finally:
            os.unlink(temporary, dir_fd=parent)
    return hashlib.sha256(raw).hexdigest()


def _verify_archive(path, binding, repo):
    raw = _bytes(path, MAX_ARCHIVE)
    if stat.S_IMODE(path.stat().st_mode) != 0o600:
        _fail("candidate archive permissions changed")
    try:
        value = json.loads(raw)
        if (set(value) != {"schema", "binding", "candidate", "history"}
                or value["schema"] != "workflow/revision-candidate-archive-v1"
                or value["binding"] != binding):
            _fail("candidate archive identity changed")
        history = base64.b64decode(value["history"], validate=True)
        header = history.split(b"\n\n", 1)[0].splitlines()
        refs = [line for line in header[1:] if not line.startswith(b"@")]
        expected = (value["candidate"]["head"] + " refs/heads/" + binding["branch"]).encode()
        if (len(history) > MAX_BYTES or refs != [expected]
                or value["candidate"]["head"] != binding["head"]):
            _fail("candidate history is not a complete exact branch bundle")
        # Header inspection bounds the verifier's output to this one known ref.
        _git_bytes(repo, "bundle", "verify", "-", input_data=history)
    except (ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise engine.ExecutionError("RETIREMENT_REQUIRED", "candidate archive is invalid") from error
    return value, hashlib.sha256(raw).hexdigest()


def _identity(repo, worktree, branch, expected_head):
    engine._reject_symlink_components(worktree, "retained worker")
    registrations = engine.worktrees(repo)
    registration = registrations.get(worktree.resolve())
    if (not worktree.is_dir() or registration is None or registration.get("branch") != "refs/heads/" + branch
            or sum(item.get("branch") == "refs/heads/" + branch for item in registrations.values()) != 1
            or engine.git_common_dir(worktree) != engine.git_common_dir(repo)
            or engine.head(worktree) != expected_head):
        _fail("retained worker identity changed")


def _admitted_termination(run_dir, execution, wave, row, prepared):
    """Replay proof already admitted by a sealed revision, never fresh authority."""
    assignment = read(engine.assignment_path(run_dir, execution, wave["wave_id"], row["task_id"]))
    engine._validate_assignment_record(assignment)
    writers = [item for item in prepared["writers"] if item["task_id"] == row["task_id"]]
    if len(writers) != 1:
        _fail("sealed revision writer identity changed")
    writer = writers[0]
    path = Path(writer["termination_path"])
    if path.absolute().parent != engine.execution_dir(run_dir, execution) / "terminations":
        _fail("sealed termination escapes its execution owner")
    observation = read(path)
    state = read(engine.task_path(run_dir, execution, wave["wave_id"], row["task_id"]))
    if (state["status"] != "superseded"
            or observation.get("schema") != "workflow/worker-termination-v1"
            or observation.get("assignment_digest") != assignment["assignment_digest"]
            or observation.get("worker_session_hash") != state.get("worker_session_hash")
            or observation.get("status") != "terminated" or not observation.get("native_handle")
            or not observation.get("observation")
            or digest(observation) != writer["proof"]["termination_sha256"]
            or writer["proof_path"] != row["proof_path"] or digest(writer["proof"]) != row["proof_sha256"]
            or read(run_dir / row["proof_path"]) != writer["proof"]):
        _fail("retained writer is not the exact stopped assignment")
    return assignment, state, observation


def _candidate_context(run_dir, execution, coordinator, wave, row, prepared, sealed):
    assignment, _, observation = _admitted_termination(run_dir, execution, wave, row, prepared)
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    require_released(run_dir, assignment)
    require_quiescent(run_dir, execution, wave_id=wave["wave_id"], task_id=row["task_id"])
    worktree = run_dir / "worktrees" / execution / "waves" / wave["wave_id"] / row["task_id"]
    branch = (f"codex/{coordinator['owner']}/{engine._safe_id(run_dir.name)}/"
              f"{engine._safe_id(execution)}/{engine._safe_id(wave['wave_id'])}/{engine._safe_id(row['task_id'])}")
    repo = _retirement_repository(run_dir, coordinator, historical=True)
    if (assignment["worktree"] != str(worktree) or assignment["branch"] != branch
            or Path(assignment["git_common_dir"]) != engine.git_common_dir(repo)):
        _fail("retained assignment escapes its exact execution owner")
    archive = engine.execution_dir(run_dir, execution) / "retired-workers" / assignment["assignment_digest"]
    snapshot = archive / "snapshot.json"
    ready = archive / "archived.json"
    terminal = archive / "retired.json"
    retained = archive / "retained.json"
    if retained.exists():
        # Reconstruct authoritative bindings below; no caller-provided identity.
        saved_binding = read(retained).get("binding")
        if not isinstance(saved_binding, dict):
            _fail("protected retention binding is invalid")
        expected_head = saved_binding.get("head")
    elif snapshot.exists():
        try:
            saved = json.loads(_bytes(snapshot, MAX_ARCHIVE))
            expected_head = saved["binding"]["head"]
        except (ValueError, KeyError, TypeError) as error:
            raise engine.ExecutionError("RETIREMENT_REQUIRED", "candidate archive is invalid") from error
    else:
        if ready.exists() or terminal.exists():
            _fail("published candidate archive is missing")
        expected_head = engine.head(worktree)
    if not isinstance(expected_head, str) or engine.SHA_RE.fullmatch(expected_head) is None:
        _fail("retained candidate HEAD is invalid")
    binding = {"assignment_digest": assignment["assignment_digest"], "retention_sha256": digest(row),
               "termination_sha256": digest(observation), "sealed_revision_sha256": sealed["sha256"],
               "worktree": str(worktree), "branch": branch, "head": expected_head,
               "git_common_dir": assignment["git_common_dir"]}
    return repo, worktree, branch, archive, binding


def _successor_publish(path, value):
    if os.path.lexists(path):
        if read(path) != value:
            _fail("immutable protected successor record changed")
    else:
        write(path, value, exclusive=True)


def _successor_codec(name, **arguments):
    import workflow_protected_archive as codec
    try:
        return getattr(codec, name)(**arguments)
    except codec.ArchiveBusy:
        raise engine.ExecutionError("WORKFLOW_BUSY", "protected successor codec proof is unavailable") from None
    except codec.ArchiveError as error:
        # A verification failure does not establish a need to retire anything.
        # Codec diagnostics are deliberately fixed and contain no source data.
        raise engine.ExecutionError(error.code, str(error)) from None


def _successor_retained(archive, binding):
    path = archive / "retained.json"
    raw = _bytes(path, 4 * 1024**2)
    receipt = read(path)
    if (set(receipt) != {"schema", "binding", "reason", "fingerprint", "disposition"}
            or receipt["schema"] != "workflow/revision-candidate-retained-v1"
            or receipt["reason"] != "sensitive_content" or receipt["binding"] != binding
            or receipt["disposition"] != "protected-retained"
            or any(os.path.lexists(archive / name) for name in ("snapshot.json", "archived.json", "retired.json"))):
        _fail("protected successor requires exact historical sensitive retention")
    return receipt, hashlib.sha256(raw).hexdigest()


def _successor_original(repo, worktree, binding, archive, execution, task):
    from workflow_protected_retention import verify
    reason = f"Agentic SDLC {execution} {task}"
    registration = engine.worktrees(repo).get(worktree.resolve(), {})
    if registration.get("locked") != reason:
        _fail("protected successor does not own the exact allocator lock")
    receipt = verify(archive / "retained.json", binding, repo)
    if receipt["fingerprint"].get("worktree_lock_sha256") != digest(reason):
        _fail("protected successor allocator lock binding changed")


def _successor_intent(run_dir, execution, wave, row, archive, binding):
    receipt, byte_sha = _successor_retained(archive, binding)
    return {"schema": "workflow/protected-retention-successor-v1", "run_id": run_dir.name,
            "execution_id": execution, "wave_id": wave["wave_id"], "task_id": row["task_id"],
            "binding": binding, "retained_bytes_sha256": byte_sha,
            "retained_sha256": digest(receipt), "limits": SUCCESSOR_LIMITS,
            "authority": "diagnostic-only"}


def _successor_storage_observation(paths):
    """Opaque storage accounting, not interpretation or adoption of codec proof."""
    counts = {"entries": 0, "stored_bytes": 0, "allocated_bytes": 0}

    def identity(value):
        return (value.st_dev, value.st_ino, value.st_mode, value.st_uid, value.st_nlink,
                value.st_size, value.st_mtime_ns, value.st_ctime_ns)

    def visit(path):
        before = path.lstat()
        if before.st_uid != os.getuid():
            _fail("protected successor storage ownership changed")
        counts["entries"] += 1
        counts["stored_bytes"] += before.st_size
        counts["allocated_bytes"] += before.st_blocks * 512
        if any(counts[key] > SUCCESSOR_LIMITS[key] for key in counts):
            _fail("protected successor retained storage exceeds its immutable ceiling")
        if stat.S_ISREG(before.st_mode):
            if before.st_nlink != 1:
                _fail("protected successor storage acquired another link")
        elif stat.S_ISLNK(before.st_mode):
            pass
        elif stat.S_ISDIR(before.st_mode):
            with os.scandir(path) as children:
                names = []
                for child in children:
                    names.append(child.name)
                    if len(names) + counts["entries"] > SUCCESSOR_LIMITS["entries"]:
                        _fail("protected successor retained entries exceed their ceiling")
            for name in sorted(names):
                visit(path / name)
        else:
            _fail("protected successor storage contains an unsupported entry")
        if identity(path.lstat()) != identity(before):
            _fail("protected successor storage changed during accounting")

    for path in paths:
        engine._reject_symlink_components(path, "protected successor storage")
        if os.path.lexists(path):
            visit(path)
    return counts


def _successor_storage(paths):
    try:
        return _successor_storage_observation(paths)
    except OSError:
        raise engine.ExecutionError("RETIREMENT_REQUIRED", "protected successor storage observation is unavailable") from None


def _successor_attempt_path(run_dir, request):
    from workflow_protected_archive import STORE
    base = run_dir / STORE
    return (base / request["archive_id"] if request["phase"] == "capture"
            else base / "quarantines" / request["recovery_id"])


def _successor_requests(root, intent):
    requests = []
    locations = sorted((root / "attempts").glob("*"))
    if len(locations) > SUCCESSOR_LIMITS["attempts"]:
        _fail("protected successor attempt ceiling exceeded")
    previous = None
    for number, location in enumerate(locations, 1):
        if location.name != f"{number:04d}":
            _fail("protected successor attempt sequence changed")
        request = read(location / "request.json")
        if (set(request) != {"schema", "successor_sha256", "number", "phase", "archive_id",
                             "recovery_id", "previous_sha256", "continuation_sha256"}
                or request["schema"] != "workflow/protected-successor-attempt-v1"
                or request["successor_sha256"] != digest(intent) or request["number"] != number
                or request["phase"] not in SUCCESSOR_PHASES
                or request["previous_sha256"] != (digest(previous) if previous else None)
                or not isinstance(request["archive_id"], str)
                or len(request["archive_id"]) != 64
                or any(c not in "0123456789abcdef" for c in request["archive_id"])
                or (request["phase"] == "capture" and request["recovery_id"] is not None)
                or (request["phase"] != "capture" and (not isinstance(request["recovery_id"], str)
                    or len(request["recovery_id"]) != 64
                    or any(c not in "0123456789abcdef" for c in request["recovery_id"])))):
            _fail("protected successor attempt binding changed")
        requests.append((location, request))
        previous = request
    identities = [request["archive_id"] if request["phase"] == "capture" else request["recovery_id"]
                  for _, request in requests]
    if len(set(identities)) != len(identities):
        _fail("protected successor attempt identity was reused")
    return requests


def _successor_attempt_intent(run_dir, request, prepared, capture):
    from workflow_protected_archive import INTENT_SCHEMA
    required = {"schema", "kind", "archive_id", "run_binding", "lock_identity", "authority"}
    required |= {"source"} if request["phase"] == "capture" else {"recovery_id", "capture_proof"}
    if (set(prepared) != required or prepared["schema"] != INTENT_SCHEMA
            or prepared["kind"] != ("capture" if request["phase"] == "capture" else "recovery")
            or prepared["archive_id"] != request["archive_id"] or prepared["authority"] != "diagnostic-only"
            or (request["phase"] != "capture" and (prepared["recovery_id"] != request["recovery_id"]
                or prepared["capture_proof"] != capture))
            or read(_successor_attempt_path(run_dir, request) / "intent.json") != prepared):
        _fail("protected successor prepared intent changed")


def _successor_phase_record(run_dir, root, intent, phase, requests, capture=None, *, value=None):
    path = root / (phase + ".json")
    if value is None and not os.path.lexists(path):
        return None
    value = read(path) if value is None else value
    if (set(value) != {"schema", "successor_sha256", "phase", "attempt", "proof"}
            or value["schema"] != "workflow/protected-successor-phase-v1"
            or value["successor_sha256"] != digest(intent) or value["phase"] != phase
            or type(value["attempt"]) is not int or not 1 <= value["attempt"] <= len(requests)):
        _fail("protected successor phase binding changed")
    location, request = requests[value["attempt"] - 1]
    if request["phase"] != phase or read(location / "complete.json") != value:
        _fail("protected successor complete attempt changed")
    prepared = read(location / "prepared.json")
    _successor_attempt_intent(run_dir, request, prepared, capture)
    if phase == "capture":
        if prepared["source"] != {"worktree": intent["binding"]["worktree"], "expected_head": intent["binding"]["head"]}:
            _fail("protected successor capture source changed")
    elif capture is None or request["archive_id"] != capture["archive_id"]:
        _fail("protected successor recovery lost its trusted capture")
    return value


def _successor_verify_phase(run_dir, root, intent, phase, requests, capture=None, *, value=None):
    value = _successor_phase_record(run_dir, root, intent, phase, requests, capture, value=value)
    if value is None:
        return None
    _, request = requests[value["attempt"] - 1]
    if phase == "capture":
        _successor_codec("verify_capture", run_root=run_dir, archive_id=request["archive_id"],
                         expected_proof=value["proof"])
    else:
        _successor_codec("verify_recovery", run_root=run_dir, archive_id=request["archive_id"],
            recovery_id=request["recovery_id"], expected_capture_proof=capture,
            expected_recovery_proof=value["proof"])
    return value


def _successor_absence(repo, worktree, branch, head, *, require_ref=True):
    registered = engine.worktrees(repo)
    if (os.path.lexists(worktree) or worktree.resolve() in registered
            or any(item.get("branch") == "refs/heads/" + branch for item in registered.values())):
        _fail("protected successor acquired a replacement checkout or registration")
    present = engine.local_branch_exists(repo, branch)
    if present and (require_ref or engine.git(repo, ["rev-parse", "refs/heads/" + branch],
                                             "verify exact protected branch") != head):
        _fail("protected successor acquired a replacement branch")


def _successor_cleaned_project(run_dir, coordinator):
    """Use the automatic owner's durable cleanup proof, never missing live state."""
    from workflow_objectives import validate_run
    import workflow_projects as projects
    import workflow_automatic as automatic
    import worktree_interop as outer_owner
    import worktree_manager as manager
    from worktree_state import load_manifest
    run = validate_run(run_dir)[0]
    project = projects.get(run_dir)
    expected = {"run_id": run_dir.name, "run_dir": str(run_dir), "owner": run["owner"],
                "home": str(run_dir.parents[2]), "git_common_dir": run["git_common_dir"],
                "logical_project_root": run.get("logical_project_root")}
    if (not run.get("automatic_outer") or project is None or project.get("state") != "cleaned"
            or any(project.get(key) != value for key, value in expected.items())):
        _fail("protected successor historical project cleanup is unproven")
    outer = project.get("outer")
    if (not isinstance(outer, dict) or outer.get("worktree") != run["git_root"]
            or outer.get("scope_cwd") != run["project_root"]
            or coordinator["git_root"] != outer["worktree"]
            or coordinator["selected_project_root"] != outer["scope_cwd"]):
        _fail("protected successor historical outer identity changed")
    primary = Path(project["source_root"])
    if (Path(project["logical_project_root"]) != primary / project["scope"]
            or engine.git_common_dir(primary) != Path(run["git_common_dir"])):
        _fail("protected successor historical repository identity changed")
    # This canonical verifier reads frozen delivery/basis/gate proofs and Git
    # ancestry only. It neither restores a lease nor consults removed Git.
    automatic.verify_delivery(run_dir)
    manager._validate_name(outer["name"])
    def records():
        return (load_manifest(primary, outer["name"], required=False),
                outer_owner.load_lease(primary, outer["name"]),
                outer_owner.load_lease_removal(primary, outer["name"]))
    before = records()
    if before != (None, None, None):
        _fail("protected successor historical outer ownership reappeared")
    manager._assert_outer_absent(primary, outer["name"], None)
    if records() != before:
        _fail("protected successor historical outer ownership changed while reading")
    if projects.get(run_dir) != project:
        _fail("protected successor historical cleanup changed while reading")
    return project


def _retirement_repository(run_dir, coordinator, *, historical=False):
    """Retained history may outlive its exactly cleaned automatic outer."""
    from workflow_objectives import validate_run
    if validate_run(run_dir)[0].get("automatic_outer"):
        from workflow_projects import get
        project = get(run_dir)
        if project is not None and project.get("state") == "cleaned":
            if not historical:
                _fail("protected successor mutation requires its live coordinator checkout")
            return Path(_successor_cleaned_project(run_dir, coordinator)["source_root"])
    return Path(coordinator["git_root"])


def _successor_state(run_dir, execution, coordinator, wave, row, archive, binding, *, complete):
    root = archive / SUCCESSOR
    intent = _successor_intent(run_dir, execution, wave, row, archive, binding)
    if read(root / "intent.json") != intent:
        _fail("protected successor immutable origin changed")
    requests = _successor_requests(root, intent)
    _successor_storage([root, *(_successor_attempt_path(run_dir, request) for _, request in requests)])
    # These envelopes are not codec proof yet. The final history traversal
    # verifies every completed attempt before this read-only operation returns.
    capture = _successor_phase_record(run_dir, root, intent, "capture", requests)
    pre = _successor_phase_record(run_dir, root, intent, "pre-recovery", requests,
                                  capture["proof"] if capture else None)
    post = _successor_phase_record(run_dir, root, intent, "post-recovery", requests,
                                   capture["proof"] if capture else None)
    preservation = {"schema": "workflow/protected-successor-preserved-v1", "successor_sha256": digest(intent),
                    "capture_sha256": digest(capture), "pre_recovery_sha256": digest(pre)}
    preserved = os.path.lexists(root / "preservation.json")
    if preserved and (capture is None or pre is None or read(root / "preservation.json") != preservation):
        _fail("protected successor preservation proof changed")
    repo, worktree, branch = _retirement_repository(run_dir, coordinator, historical=True), Path(binding["worktree"]), binding["branch"]
    removed = {"schema": "workflow/protected-successor-removed-v1", "preservation_sha256": digest(preservation)}
    if post is not None and not os.path.lexists(root / "removed.json"):
        _fail("protected successor post-removal proof lost its removal binding")
    if os.path.lexists(worktree):
        if any(os.path.lexists(root / name) for name in ("removed.json", "post-recovery.json", "release-ready.json", "complete.json")):
            _fail("protected successor removed checkout reappeared")
        _successor_original(repo, worktree, binding, archive, execution, row["task_id"])
    else:
        if not preserved:
            _fail("protected successor source disappeared before preservation")
        _successor_absence(repo, worktree, branch, binding["head"],
                           require_ref=os.path.lexists(root / "removed.json"))
    if os.path.lexists(root / "removed.json") and read(root / "removed.json") != removed:
        _fail("protected successor removal proof changed")
    release = {"schema": "workflow/protected-successor-release-v1", "removed_sha256": digest(removed),
               "post_recovery_sha256": digest(post)}
    if os.path.lexists(root / "release-ready.json") and (
            post is None or not os.path.lexists(root / "removed.json") or read(root / "release-ready.json") != release):
        _fail("protected successor release proof changed")
    terminal = {"schema": "workflow/protected-successor-complete-v1", "release_sha256": digest(release)}
    finished = os.path.lexists(root / "complete.json")
    if finished and (not os.path.lexists(root / "release-ready.json") or read(root / "complete.json") != terminal):
        _fail("protected successor terminal proof changed")
    if complete and not finished:
        _fail("protected successor has not completed independent preservation and release")
    if finished:
        _successor_release_verified(run_dir, execution, coordinator, wave, row, binding)
    _successor_history(run_dir, root, intent, requests, capture["proof"] if capture else None,
                       selected_phases={"capture": capture, "pre-recovery": pre, "post-recovery": post},
                       finished=finished)
    return {"root": root, "intent": intent, "requests": requests, "capture": capture, "pre": pre, "post": post,
            "preservation": preservation, "removed": removed, "release": release, "terminal": terminal,
            "complete": finished, "absent": not os.path.lexists(worktree)}


def _successor_release_verified(run_dir, execution, coordinator, wave, row, binding):
    from workflow_objectives import validate_run
    run = validate_run(run_dir)[0]
    historical = None
    if run.get("shared_admission"):
        from workflow_projects import _capacity
        from workflow_state import lock
        home = run_dir.parent.parent.parent
        with lock(home / "workflow-capacity"):
            _, value = _capacity(home)
            reservation = value["runs"].get(str(run_dir))
            if reservation is not None and f"{execution}/{wave['wave_id']}/{row['task_id']}" in reservation["worktrees"]:
                _fail("protected successor physical charge release is unproven")
        if reservation is None:
            historical = _successor_cleaned_project(run_dir, coordinator)
    import workflow_interop as interop
    state = interop.load(run_dir)
    if historical is not None and (state is None or state.get("mode") != "managed"):
        _fail("protected successor historical outer release is missing")
    if state is not None and state["mode"] == "managed":
        if historical is None and run.get("automatic_outer"):
            from workflow_projects import get
            project = get(run_dir)
            if project is not None and project.get("state") == "cleaned":
                historical = _successor_cleaned_project(run_dir, coordinator)
        if historical is not None:
            if (state.get("name") != historical["outer"]["name"] or state.get("released") is not True
                    or state.get("outer_integration_status") != "integrated"
                    or state.get("promoted_head") != historical["delivery"]["child_head"]
                    or state.get("source_integration_head") != historical["delivery"]["head"]):
                _fail("protected successor historical outer release binding changed")
            return
        # The general task-lease inspector may reconcile its manifest marker.
        # Historical readers must instead consume the existing exact owner state.
        import worktree_manager as manager
        import worktree_interop as outer_owner
        from worktree_state import load_manifest
        primary, _ = manager.discover_repository(Path(coordinator["selected_project_root"]))
        inspected = outer_owner.lifecycle_lease(primary, state["name"], allow_external_transition=False)
        expected = {"owner_kind": run["owner"], "name": state["name"], "token": state["lease_id"],
                    "run_id": run_dir.name, "workspace": str(run_dir.resolve()),
                    "task_scope": state["project_scope"], "initial_head": state["initial_head"]}
        manifest = load_manifest(primary, state["name"])
        if (inspected is None or any(inspected.get(key) != value for key, value in expected.items())
                or manifest.lease_owner != run["owner"] or manifest.lease_token != state["lease_id"]
                or manifest.lease_state != inspected["state"]):
            _fail("protected successor outer resource identity changed")
        resources = [item for item in inspected["resources"] if item["path"] == binding["worktree"]
                     and item["branch"] == binding["branch"] and item["kind"] == "worker"]
        if len(resources) != 1 or resources[0]["state"] != "absent":
            _fail("protected successor outer resource release is unproven")
        if (outer_owner.lifecycle_lease(primary, state["name"], allow_external_transition=False) != inspected
                or load_manifest(primary, state["name"]) != manifest):
            _fail("protected successor outer resource changed while reading")


def _successor_history(run_dir, root, intent, requests, capture, *, selected_phases, finished):
    previous_phase = -1
    observed_records = {}
    observed_dispositions = {}
    for number, (location, request) in enumerate(requests):
        phase = SUCCESSOR_PHASES.index(request["phase"])
        if phase < previous_phase or phase > previous_phase + 1:
            _fail("protected successor phase sequence changed")
        if phase == previous_phase:
            earlier = requests[number - 1][0]
            records = [earlier / name for name in ("incomplete.json", "orphan.json")
                       if os.path.lexists(earlier / name)]
            if len(records) != 1 or request["continuation_sha256"] != digest(read(records[0])):
                _fail("protected successor continuation lost its prior evidence")
        elif request["continuation_sha256"] is not None:
            _fail("protected successor initial phase acquired an invalid continuation")
        previous_phase = phase
        terminal_records = [name for name in ("complete.json", "incomplete.json", "orphan.json")
                            if os.path.lexists(location / name)]
        observed_dispositions[location] = terminal_records
        if len(terminal_records) > 1:
            _fail("protected successor attempt has conflicting dispositions")
        if "complete.json" in terminal_records:
            value = read(location / "complete.json")
            observed_records[location / "complete.json"] = value
            observed_records[location / "prepared.json"] = read(location / "prepared.json")
            if value.get("attempt") != number + 1:
                _fail("protected successor complete attempt sequence changed")
            selected = selected_phases[request["phase"]]
            if selected is not None and value != selected:
                _fail("protected successor selected attempt changed while reading")
            _successor_verify_phase(run_dir, root, intent, request["phase"], requests, capture,
                                    value=value)
        elif "incomplete.json" in terminal_records:
            saved = read(location / "incomplete.json")
            prepared = read(location / "prepared.json")
            observed_records[location / "incomplete.json"] = saved
            observed_records[location / "prepared.json"] = prepared
            _successor_attempt_intent(run_dir, request, prepared, capture)
            observed = _successor_observe(run_dir, prepared)
            if saved != {"schema": "workflow/protected-successor-incomplete-v1",
                         "request_sha256": digest(request), "observation": observed} or observed["state"] != "partial":
                _fail("protected successor partial evidence changed")
        elif "orphan.json" in terminal_records:
            saved = read(location / "orphan.json")
            observed_records[location / "orphan.json"] = saved
            if (saved != {
                    "schema": "workflow/protected-successor-orphan-v1", "request_sha256": digest(request),
                    "quiescence": "serialized-python-only-prepare", "data_admitted": False}
                    or os.path.lexists(location / "prepared.json")
                    or not os.path.lexists(_successor_attempt_path(run_dir, request))):
                _fail("protected successor orphan evidence changed")
        elif finished or number != len(requests) - 1:
            _fail("protected successor has an unaccounted pending attempt")
    if _successor_requests(root, intent) != requests:
        _fail("protected successor attempt history changed while reading")
    for location, dispositions in observed_dispositions.items():
        current = [name for name in ("complete.json", "incomplete.json", "orphan.json")
                   if os.path.lexists(location / name)]
        if current != dispositions or ("orphan.json" in current and os.path.lexists(location / "prepared.json")):
            _fail("protected successor attempt disposition changed while reading")
    for path, value in observed_records.items():
        if read(path) != value:
            _fail("protected successor attempt record changed while reading")
    for phase, selected in selected_phases.items():
        path = root / (phase + ".json")
        if (read(path) if os.path.lexists(path) else None) != selected:
            _fail("protected successor selected phase changed while reading")


def _successor_admission(run_dir, root, intent, phase, requests):
    from workflow_protected_archive import MAX_BYTES as bound, MAX_ENTRIES as entries, MAX_METADATA
    stages = len(SUCCESSOR_PHASES) - SUCCESSOR_PHASES.index(phase)
    if len(requests) + stages > SUCCESSOR_LIMITS["attempts"]:
        _fail("protected successor needs reserved slots for every remaining healthy phase")
    retained = _successor_storage([root, *(_successor_attempt_path(run_dir, request) for _, request in requests)])
    if (retained["entries"] + stages * entries > SUCCESSOR_LIMITS["entries"]
            or any(retained[key] + stages * bound > SUCCESSOR_LIMITS[key]
                   for key in ("stored_bytes", "allocated_bytes"))):
        _fail("protected successor cannot retain another complete recovery within its ceiling")
    if shutil.disk_usage(run_dir).free < stages * (bound + MAX_METADATA + entries * 8192):
        _fail("protected successor lacks disk headroom for all remaining independent recoveries")


def _successor_observe(run_dir, prepared):
    value = _successor_codec("observe_attempt", run_root=run_dir, expected_intent=prepared)
    counts = value.get("retained_counts", {})
    if (set(value) != {"schema", "intent_sha256", "state", "quiescence", "retained_counts", "retained_sha256", "proof"}
            or value["schema"] != "workflow/protected-archive-observation-v1"
            or any(not isinstance(value[key], str) or len(value[key]) != 64
                   or any(c not in "0123456789abcdef" for c in value[key])
                   for key in ("intent_sha256", "retained_sha256"))
            or set(counts) != {"entries", "stored_bytes", "allocated_bytes"}
            or any(type(counts[key]) is not int or not 0 <= counts[key] <= SUCCESSOR_LIMITS[key] for key in counts)
            or value.get("state") not in {"prepared", "partial", "complete"}
            or (value["state"] == "complete") != isinstance(value["proof"], dict)
            or value.get("quiescence") != {"lock_identity": prepared["lock_identity"], "exclusive_observed": True}):
        _fail("protected successor prior attempt is not exactly quiescent")
    return value


def _successor_phase(run_dir, root, intent, phase, capture=None):
    requests = _successor_requests(root, intent)
    existing = _successor_verify_phase(run_dir, root, intent, phase, requests, capture)
    if existing is not None:
        return existing
    selected = [(path, request) for path, request in requests if request["phase"] == phase]
    continuation = None
    location = request = prepared = None
    if selected:
        location, request = selected[-1]
        if os.path.lexists(location / "complete.json"):
            value = _successor_verify_phase(run_dir, root, intent, phase, requests, capture,
                                            value=read(location / "complete.json"))
            _successor_publish(root / (phase + ".json"), value)
            return value
        if os.path.lexists(location / "prepared.json"):
            prepared = read(location / "prepared.json")
            _successor_attempt_intent(run_dir, request, prepared, capture)
            observed = _successor_observe(run_dir, prepared)
            if os.path.lexists(location / "incomplete.json"):
                previous = read(location / "incomplete.json")
                if (set(previous) != {"schema", "request_sha256", "observation"}
                        or previous["schema"] != "workflow/protected-successor-incomplete-v1"
                        or previous["request_sha256"] != digest(request)
                        or previous["observation"] != observed or observed["state"] != "partial"):
                    _fail("protected successor retained partial evidence changed")
                continuation = digest(previous)
                location = request = prepared = None
            elif observed["state"] == "partial":
                _successor_publish(location / "incomplete.json", {
                    "schema": "workflow/protected-successor-incomplete-v1",
                    "request_sha256": digest(request), "observation": observed})
                _fail("protected successor partial attempt retained; resume through its exact owner")
        elif os.path.lexists(_successor_attempt_path(run_dir, request)):
            # prepare is synchronous Python-only and runs under this same trusted
            # transition lock. Without the parent receipt no data operation was
            # admitted. Never discover/adopt its lock inode or its intent.
            orphan = {"schema": "workflow/protected-successor-orphan-v1", "request_sha256": digest(request),
                      "quiescence": "serialized-python-only-prepare", "data_admitted": False}
            _successor_publish(location / "orphan.json", orphan)
            continuation = digest(orphan)
            location = request = None
    if request is None:
        _successor_admission(run_dir, root, intent, phase, requests)
        number = len(requests) + 1
        location = root / "attempts" / f"{number:04d}"
        request = {"schema": "workflow/protected-successor-attempt-v1", "successor_sha256": digest(intent),
                   "number": number, "phase": phase, "archive_id": (uuid.uuid4().hex + uuid.uuid4().hex
                       if phase == "capture" else capture["archive_id"]),
                   "recovery_id": None if phase == "capture" else uuid.uuid4().hex + uuid.uuid4().hex,
                   "previous_sha256": digest(requests[-1][1]) if requests else None,
                   "continuation_sha256": continuation}
        _successor_publish(location / "request.json", request)
        requests.append((location, request))
    if prepared is None:
        arguments = {"run_root": run_dir, "kind": "capture" if phase == "capture" else "recovery",
                     "archive_id": request["archive_id"]}
        if phase == "capture":
            arguments["source"] = {"worktree": intent["binding"]["worktree"], "expected_head": intent["binding"]["head"]}
        else:
            arguments.update(recovery_id=request["recovery_id"], expected_capture_proof=capture)
        prepared = _successor_codec("prepare_attempt", **arguments)
        _successor_publish(location / "prepared.json", prepared)
    _successor_attempt_intent(run_dir, request, prepared, capture)
    if phase == "capture":
        proof = _successor_codec("capture", worktree=Path(intent["binding"]["worktree"]), run_root=run_dir,
            archive_id=request["archive_id"], expected_head=intent["binding"]["head"], expected_intent=prepared)
        _successor_codec("verify_capture", run_root=run_dir, archive_id=request["archive_id"], expected_proof=proof)
    else:
        proof = _successor_codec("recover", run_root=run_dir, archive_id=request["archive_id"],
            recovery_id=request["recovery_id"], expected_proof=capture, expected_intent=prepared)
        _successor_codec("verify_recovery", run_root=run_dir, archive_id=request["archive_id"],
            recovery_id=request["recovery_id"], expected_capture_proof=capture, expected_recovery_proof=proof)
    value = {"schema": "workflow/protected-successor-phase-v1", "successor_sha256": digest(intent),
             "phase": phase, "attempt": request["number"], "proof": proof}
    _successor_publish(location / "complete.json", value)
    _successor_publish(root / (phase + ".json"), value)
    return value


def _successor_authority(run_dir, execution, coordinator, wave, prepared, sealed):
    from agent_runtime import native_session_id
    from workflow_objectives import authorize_coordinator, _writers_quiescent
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    from workflow_publication import _basis
    _retirement_repository(run_dir, coordinator)
    authorize_coordinator(run_dir, native_session_id())
    if (wave["status"] != "superseded" or wave.get("active_task_ids") or wave.get("integrated_task_ids")
            or coordinator.get("active_wave") == wave["wave_id"]
            or prepared["basis_sha256"] == _basis(run_dir, execution)):
        _fail("protected successor cannot retire a current or integrated worker")
    if prepared["schema"] == "workflow/test-revision-prepare-v1":
        from workflow_revision import _test_revision_isolation
        _test_revision_isolation(run_dir, execution, coordinator, wave["wave_id"], sealed_retirement=sealed["sha256"])
    else:
        _writers_quiescent(run_dir)
        require_released(run_dir)
        require_quiescent(run_dir, execution)


def _retire_successor(run_dir, execution, coordinator, wave, row, prepared, sealed, archive, binding):
    _successor_authority(run_dir, execution, coordinator, wave, prepared, sealed)
    state = _successor_state(run_dir, execution, coordinator, wave, row, archive, binding, complete=False)
    if state["complete"]:
        return
    root, intent = state["root"], state["intent"]
    repo, worktree, branch = Path(coordinator["git_root"]), Path(binding["worktree"]), binding["branch"]
    capture = _successor_phase(run_dir, root, intent, "capture")
    pre = _successor_phase(run_dir, root, intent, "pre-recovery", capture["proof"])
    preservation = {"schema": "workflow/protected-successor-preserved-v1", "successor_sha256": digest(intent),
                    "capture_sha256": digest(capture), "pre_recovery_sha256": digest(pre)}
    if not os.path.lexists(root / "preservation.json"):
        _successor_original(repo, worktree, binding, archive, execution, row["task_id"])
        if _successor_intent(run_dir, execution, wave, row, archive, binding) != intent:
            _fail("protected successor original receipt changed before preservation")
        _successor_publish(root / "preservation.json", preservation)
    _successor_authority(run_dir, execution, coordinator, wave, prepared, sealed)
    # Replay admitted historical termination and current assignment-specific
    # leases/validators immediately before removal, not only at startup.
    if _candidate_context(run_dir, execution, coordinator, wave, row, prepared, sealed)[4] != binding:
        _fail("protected successor ownership changed before removal")
    if os.path.lexists(worktree):
        _successor_original(repo, worktree, binding, archive, execution, row["task_id"])
        engine.git(repo, ["worktree", "remove", "--force", "--force", str(worktree)],
                   "retire exactly owned protected worker")
    _successor_absence(repo, worktree, branch, binding["head"], require_ref=False)
    if engine.local_branch_exists(repo, branch):
        engine.git(repo, ["update-ref", "-d", "refs/heads/" + branch, binding["head"]],
                   "retire exact protected worker branch")
    _successor_absence(repo, worktree, branch, binding["head"])
    removed = {"schema": "workflow/protected-successor-removed-v1", "preservation_sha256": digest(preservation)}
    _successor_publish(root / "removed.json", removed)
    post = _successor_phase(run_dir, root, intent, "post-recovery", capture["proof"])
    # Both restored copies and all archive bytes are verified again without the
    # original checkout before the first physical-charge release effect.
    _successor_state(run_dir, execution, coordinator, wave, row, archive, binding, complete=False)
    release = {"schema": "workflow/protected-successor-release-v1", "removed_sha256": digest(removed),
               "post_recovery_sha256": digest(post)}
    _successor_publish(root / "release-ready.json", release)
    _successor_absence(repo, worktree, branch, binding["head"])
    engine._interop("protected worker release", engine.record_outer_resource, run_dir,
                    Path(coordinator["selected_project_root"]), kind="worker", path=worktree,
                    branch=branch, state="absent")
    from workflow_objectives import validate_run
    if validate_run(run_dir)[0].get("shared_admission"):
        from workflow_projects import release_resources
        release_resources(run_dir, "worktrees", [f"{execution}/{wave['wave_id']}/{row['task_id']}"])
    _successor_release_verified(run_dir, execution, coordinator, wave, row, binding)
    _successor_publish(root / "complete.json", {
        "schema": "workflow/protected-successor-complete-v1", "release_sha256": digest(release)})


def retire_sensitive_revision_worker(run_dir, execution, wave_id, task_id):
    """Explicit owner retirement of one historical sensitive diagnostic only."""
    with engine._execution_transition_lock(run_dir, execution):
        _retirement_repository(run_dir, engine._load_coordinator(run_dir, execution))
        coordinator, wave, row, prepared, sealed = _sealed_context(run_dir, execution, wave_id, task_id)
        repo, worktree, _, archive, binding = _candidate_context(
            run_dir, execution, coordinator, wave, row, prepared, sealed)
        _successor_authority(run_dir, execution, coordinator, wave, prepared, sealed)
        if not os.path.lexists(archive / SUCCESSOR / "intent.json"):
            _successor_original(repo, worktree, binding, archive, execution, task_id)
            _successor_publish(archive / SUCCESSOR / "intent.json",
                               _successor_intent(run_dir, execution, wave, row, archive, binding))
        _retire_successor(run_dir, execution, coordinator, wave, row, prepared, sealed, archive, binding)
        assignment = read(engine.assignment_path(run_dir, execution, wave_id, task_id))
        return protected_disposition(run_dir, assignment)


def _retire(run_dir, execution, coordinator, wave, row, prepared, sealed, *, verify_only=False):
    if not verify_only:
        _retirement_repository(run_dir, coordinator)
    repo, worktree, branch, archive, binding = _candidate_context(
        run_dir, execution, coordinator, wave, row, prepared, sealed)
    expected_head = binding["head"]
    snapshot, ready, terminal, retained = (archive / name for name in
                                         ("snapshot.json", "archived.json", "retired.json", "retained.json"))
    if retained.exists():
        from workflow_protected_retention import verify
        if any(path.exists() for path in (snapshot, ready, terminal)):
            _fail("candidate has conflicting archive and retention dispositions")
        if os.path.lexists(archive / SUCCESSOR):
            if verify_only:
                _successor_state(run_dir, execution, coordinator, wave, row, archive, binding, complete=True)
            else:
                _retire_successor(run_dir, execution, coordinator, wave, row, prepared, sealed, archive, binding)
        else:
            verify(retained, binding, repo)
        return
    if verify_only and not all(path.exists() for path in (snapshot, ready, terminal)):
        _fail("ordinary archive verification requires complete existing receipts")
    if not snapshot.exists():
        _identity(repo, worktree, branch, expected_head)
        try:
            candidate = _snapshot(worktree)
            history = _git_bytes(worktree, "bundle", "create", "-", "refs/heads/" + branch)
            _save_snapshot(snapshot, {"schema": "workflow/revision-candidate-archive-v1", "binding": binding,
                                      "candidate": candidate, "history": _encoded(history)})
        except ArchiveIneligible as error:
            from workflow_protected_retention import retain
            retain(retained, binding, repo, str(error))
            return
    saved, snapshot_sha256 = _verify_archive(snapshot, binding, repo)
    receipt = {"schema": "workflow/revision-candidate-archived-v1", "binding": binding,
               "snapshot_sha256": snapshot_sha256}
    if ready.exists():
        if read(ready) != receipt:
            _fail("immutable candidate archive receipt changed")
    elif os.path.lexists(worktree):
        _identity(repo, worktree, branch, expected_head)
        if _snapshot(worktree) != saved["candidate"]:
            _fail("candidate drifted before archive publication")
        write(ready, receipt, exclusive=True)
    else:
        _fail("candidate disappeared before archive publication")
    final = {"schema": "workflow/revision-candidate-retired-v1", "archive_sha256": digest(receipt)}
    if terminal.exists():
        if (read(terminal) != final or os.path.lexists(worktree)
                or worktree.resolve() in engine.worktrees(repo) or engine.local_branch_exists(repo, branch)):
            _fail("retired candidate evidence or absence changed")
        return
    if os.path.lexists(worktree):
        if terminal.exists():
            _fail("retired worker path reappeared")
        _identity(repo, worktree, branch, expected_head)
        if _snapshot(worktree) != saved["candidate"]:
            _fail("candidate drifted before exact retirement")
        engine.git(repo, ["worktree", "unlock", str(worktree)], "unlock archived worker", check=False)
        engine.git(repo, ["worktree", "remove", "--force", str(worktree)], "retire archived worker")
    if worktree.resolve() in engine.worktrees(repo):
        _fail("retained worker registration remains unresolved")
    if engine.local_branch_exists(repo, branch):
        if terminal.exists():
            _fail("retired worker branch reappeared")
        if any(item.get("branch") == "refs/heads/" + branch for item in engine.worktrees(repo).values()):
            _fail("retained branch acquired another checkout")
        engine.git(repo, ["update-ref", "-d", "refs/heads/" + branch, expected_head], "retire exact archived branch")
    if os.path.lexists(worktree) or engine.local_branch_exists(repo, branch):
        _fail("retained worker absence is unproven")
    engine._interop("archived worker release", engine.record_outer_resource, run_dir,
                    Path(coordinator["selected_project_root"]), kind="worker", path=worktree,
                    branch=branch, state="absent")
    from workflow_objectives import validate_run
    if validate_run(run_dir)[0].get("shared_admission"):
        from workflow_projects import release_resources
        release_resources(run_dir, "worktrees", [f"{execution}/{wave['wave_id']}/{row['task_id']}"])
    write(terminal, final, exclusive=True)


def _sealed_context(run_dir, execution, wave_id, task_id):
    from workflow_revision import _read, _directory, _history_key
    assignment = read(engine.assignment_path(run_dir, execution, wave_id, task_id))
    engine._validate_assignment_record(assignment)
    coordinator = engine._load_coordinator(run_dir, execution)
    wave = read(engine.wave_path(run_dir, execution, wave_id))
    kinds = [kind for kind in ("test", "design", "validation", "source") if wave.get(kind + "_revision_id")]
    if (wave_id not in coordinator["wave_ids"] or wave["status"] != "superseded"
            or wave.get("active_task_ids") or wave.get("integrated_task_ids") or len(kinds) != 1):
        _fail("protected retention requires one exact superseded revision wave")
    kind = kinds[0]
    revision = wave[kind + "_revision_id"]
    location = _directory(run_dir, execution, revision, kind)
    prepared = _read(location / "prepare.json", f"workflow/{kind}-revision-prepare-v1")
    sealed = _read(location / "sealed.json", f"workflow/{kind}-revision-sealed-v1")
    if (prepared["execution_id"] != execution or prepared["wave_id"] != wave_id
            or prepared["revision_id"] != revision or sealed["revision_id"] != revision
            or sealed["prepare_sha256"] != prepared["sha256"]
            or sealed["sha256"] not in coordinator.get(_history_key(kind), [])
            or not engine._is_ancestor(_retirement_repository(run_dir, coordinator, historical=True), sealed["head"], coordinator["integration_head"])):
        _fail("protected retention revision binding changed")
    retention = read(engine.execution_dir(run_dir, execution) / "retentions" / (wave_id + ".json"))
    rows = retention.get("assignments", [])
    allocated = {task for task in wave["task_ids"]
                 if engine.assignment_path(run_dir, execution, wave_id, task).exists()}
    if (not isinstance(rows, list) or len(rows) != len(allocated)
            or any(not isinstance(row, dict) for row in rows)
            or {row.get("task_id") for row in rows} != allocated
            or len(prepared["writers"]) != len(allocated)
            or {row.get("task_id") for row in prepared["writers"]} != allocated):
        _fail("sealed revision retention membership changed")
    matching = [row for row in rows if row.get("task_id") == task_id]
    if (retention.get("schema") != "workflow/retained-wave-v1" or retention.get("wave_id") != wave_id
            or len(matching) != 1 or matching[0].get("assignment_digest") != assignment["assignment_digest"]
            or matching[0].get("disposition") != "retained-recovery"):
        _fail("protected retention assignment binding changed")
    return coordinator, wave, matching[0], prepared, sealed


def observe_sealed_termination(run_dir, execution, wave_id, task_id):
    """Read exact historical native proof through its authoritative sealed chain."""
    _, wave, row, prepared, _ = _sealed_context(run_dir, execution, wave_id, task_id)
    return _admitted_termination(run_dir, execution, wave, row, prepared)


def isolation_checkout(run_dir, execution, wave_id, task_id, sealed_sha256):
    """Prove a TEST target's current path/ref, including exact interrupted absence.

    This is read-only preflight, never a caller-selected cleanup exemption.
    The shared isolation guard still reserves the logical target path and ref.
    """
    from workflow_publication import _basis
    coordinator, wave, row, prepared, sealed = _sealed_context(run_dir, execution, wave_id, task_id)
    if (prepared["schema"] != "workflow/test-revision-prepare-v1" or sealed["sha256"] != sealed_sha256
            or prepared["basis_sha256"] == _basis(run_dir, execution)):
        _fail("isolated retirement requires the exact sealed TEST and fresh basis")
    repo, worktree, branch, archive, binding = _candidate_context(
        run_dir, execution, coordinator, wave, row, prepared, sealed)
    snapshot, ready, terminal, retained = (archive / name for name in
                                         ("snapshot.json", "archived.json", "retired.json", "retained.json"))
    if retained.exists():
        from workflow_protected_retention import verify
        if any(path.exists() for path in (snapshot, ready, terminal)):
            _fail("candidate has conflicting archive and retention dispositions")
        if os.path.lexists(archive / SUCCESSOR):
            state = _successor_state(run_dir, execution, coordinator, wave, row, archive, binding, complete=False)
            return state["absent"]
        verify(retained, binding, repo)
        return False
    if os.path.lexists(worktree):
        if terminal.exists():
            _fail("retired worker path reappeared")
        _identity(repo, worktree, branch, binding["head"])
        if snapshot.exists():
            saved, snapshot_sha256 = _verify_archive(snapshot, binding, repo)
            # Authenticate the archive against its published receipt before
            # trusting its contents for the live-worktree drift comparison.
            receipt = {"schema": "workflow/revision-candidate-archived-v1", "binding": binding,
                       "snapshot_sha256": snapshot_sha256}
            if ready.exists() and read(ready) != receipt:
                _fail("immutable candidate archive receipt changed")
            if _snapshot(worktree) != saved["candidate"]:
                _fail("candidate drifted before isolated retirement")
        return False
    # A missing path alone never proves removal. It must follow exact verified
    # archive publication, including a cut before branch/resource release.
    _saved, snapshot_sha256 = _verify_archive(snapshot, binding, repo)
    receipt = {"schema": "workflow/revision-candidate-archived-v1", "binding": binding,
               "snapshot_sha256": snapshot_sha256}
    registered = engine.worktrees(repo)
    if (read(ready) != receipt or worktree.resolve() in registered
            or any(item.get("branch") == "refs/heads/" + branch for item in registered.values())):
        _fail("absent candidate lost its exact archive or acquired another owner")
    present = engine.local_branch_exists(repo, branch)
    if present and engine.git(repo, ["rev-parse", "refs/heads/" + branch], "verify retained branch") != binding["head"]:
        _fail("absent candidate branch changed before retirement")
    if terminal.exists() and (present or read(terminal) != {
            "schema": "workflow/revision-candidate-retired-v1", "archive_sha256": digest(receipt)}):
        _fail("retired candidate evidence or absence changed")
    return True


def protected_disposition(run_dir, assignment):
    """Read and verify one retained diagnostic, even while unrelated tasks run."""
    from workflow_protected_retention import verify
    execution, wave_id, task_id = (assignment[key] for key in ("execution_id", "wave_id", "task_id"))
    archive = engine.execution_dir(run_dir, execution) / "retired-workers" / assignment["assignment_digest"]
    path = archive / "retained.json"
    if not path.exists():
        if os.path.lexists(archive / SUCCESSOR):
            _fail("protected successor lost its original retained receipt")
        return None
    from workflow_protected_retention import CURRENT_SCHEMA
    if read(path).get("schema") == CURRENT_SCHEMA:
        if os.path.lexists(archive / SUCCESSOR):
            _fail("current-contract retention cannot acquire a protected successor")
        from workflow_current_retention import disposition
        return disposition(run_dir, assignment)
    coordinator, wave, row, prepared, sealed = _sealed_context(run_dir, execution, wave_id, task_id)
    repo, _, _, archive, binding = _candidate_context(
        run_dir, execution, coordinator, wave, row, prepared, sealed)
    if binding["assignment_digest"] != assignment["assignment_digest"]:
        _fail("protected assignment pointer changed")
    if any((archive / name).exists() for name in ("snapshot.json", "archived.json", "retired.json")):
        _fail("protected retention conflicts with archive evidence")
    if os.path.lexists(archive / SUCCESSOR):
        state = _successor_state(run_dir, execution, coordinator, wave, row, archive, binding, complete=True)
        return {"kind": "worker-diagnostic", "execution_id": execution,
                "assignment_digest": assignment["assignment_digest"],
                "disposition": "protected-archived-diagnostic", "authority": "diagnostic-only",
                "retention_sha256": state["intent"]["retained_sha256"],
                "successor_sha256": digest(state["terminal"])}
    receipt = verify(path, binding, repo)
    return {"kind": "worker", "path": assignment["worktree"], "branch": assignment["branch"],
            "execution_id": execution, "assignment_digest": assignment["assignment_digest"],
            "disposition": "protected-retained", "retention_sha256": digest(receipt)}


def _inventory_record(path, *, limit=4 * 1024**2):
    """Bind one owner's metadata record, including an explicitly absent record.

    This is not candidate proof: the ordinary full verifier must run between
    observations. No record or observation is persisted or accepted as authority.
    """
    if not os.path.lexists(path):
        return None
    before = path.lstat()
    raw = _bytes(path, limit)
    after = path.lstat()
    def identity(value):
        return (value.st_dev, value.st_ino, value.st_mode, value.st_uid,
                value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
    if identity(before) != identity(after):
        _fail("retained inventory metadata changed during observation")
    return identity(after), hashlib.sha256(raw).hexdigest()


def _inventory_members(path, *, limit=64):
    if not os.path.lexists(path):
        return None
    with directory(path) as descriptor:
        before = os.fstat(descriptor)
        names = sorted(os.listdir(descriptor))
        after = os.fstat(descriptor)
        if (len(names) > limit or (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns)):
            _fail("retained inventory membership changed or exceeds its bound")
        return (after.st_dev, after.st_ino, after.st_mode, after.st_uid), names


def _inventory_binding(run_dir, assignment):
    """Owner-defined metadata and current predicates for one fresh read interval.

    Call only while the execution remains excluded, before and after its full
    protected_disposition verification and at final publication. Full candidate
    and codec byte proofs are never replaced by this binding or reused by another
    operation. Selected immutable records are compared exactly; mutable leases,
    Git identities and resource-release predicates are re-evaluated by owners.
    """
    execution, wave_id, task_id = (assignment[key] for key in ("execution_id", "wave_id", "task_id"))
    archive = engine.execution_dir(run_dir, execution) / "retired-workers" / assignment["assignment_digest"]
    retained = archive / "retained.json"
    result = {"retained": _inventory_record(retained),
              "successor_present": os.path.lexists(archive / SUCCESSOR),
              "worktree_present": os.path.lexists(assignment["worktree"])}
    if result["retained"] is None:
        return result
    from workflow_protected_retention import CURRENT_SCHEMA
    if read(retained).get("schema") == CURRENT_SCHEMA:
        from workflow_current_retention import _inventory_binding as current_binding
        result["current"] = current_binding(run_dir, assignment)
        return result
    context = _sealed_context(run_dir, execution, wave_id, task_id)
    coordinator, wave, row, prepared, sealed = context
    repo, worktree, branch, expected_archive, binding = _candidate_context(
        run_dir, execution, coordinator, wave, row, prepared, sealed)
    if expected_archive != archive or binding["assignment_digest"] != assignment["assignment_digest"]:
        _fail("retained inventory selected assignment changed")
    result["context"] = context
    result["binding"] = binding
    result["native"] = _admitted_termination(run_dir, execution, wave, row, prepared)
    result["retention"] = _inventory_record(engine.execution_dir(run_dir, execution) / "retentions" / (wave_id + ".json"))
    result["archive_members"] = _inventory_members(archive)
    if not result["successor_present"]:
        _identity(repo, worktree, branch, binding["head"])
        result["registration"] = engine.worktrees(repo).get(worktree.resolve())
        from workflow_protected_retention import _inventory_binding as protected_binding
        result["candidate_read_set"] = protected_binding(worktree)
        return result
    root = archive / SUCCESSOR
    intent = _successor_intent(run_dir, execution, wave, row, archive, binding)
    requests = _successor_requests(root, intent)
    result["successor_members"] = _inventory_members(root)
    result["attempt_members"] = _inventory_members(root / "attempts", limit=SUCCESSOR_LIMITS["attempts"])
    result["successor_records"] = {name: _inventory_record(root / name) for name in (
        "intent.json", "capture.json", "pre-recovery.json", "post-recovery.json",
        "preservation.json", "removed.json", "release-ready.json", "complete.json")}
    observations = []
    from workflow_protected_archive import MAX_METADATA, PAYLOADS
    for location, request in requests:
        target = _successor_attempt_path(run_dir, request)
        attempt_read_set = None
        if os.path.lexists(location / "orphan.json"):
            if (read(location / "orphan.json") != {
                    "schema": "workflow/protected-successor-orphan-v1", "request_sha256": digest(request),
                    "quiescence": "serialized-python-only-prepare", "data_admitted": False}
                    or any(os.path.lexists(location / name) for name in ("prepared.json", "complete.json", "incomplete.json"))
                    or not os.path.lexists(target)):
                _fail("protected successor orphan evidence changed")
            attempt_read_set = _successor_codec("_inventory_orphan_binding", run_root=run_dir,
                kind="capture" if request["phase"] == "capture" else "recovery",
                archive_id=request["archive_id"], recovery_id=request["recovery_id"])
        elif os.path.lexists(target):
            attempt_read_set = _successor_codec("_inventory_binding", run_root=run_dir,
                                               expected_intent=read(target / "intent.json"))
        observations.append({"request": request, "members": _inventory_members(location),
            "records": {name: _inventory_record(location / name) for name in (
                "request.json", "prepared.json", "complete.json", "incomplete.json", "orphan.json")},
            "codec_members": _inventory_members(target),
            "codec_records": {name: _inventory_record(target / name, limit=MAX_METADATA) for name in (
                "intent.json", "started.json", "manifest.json", "capture.json",
                "materialized.json", "recovery.json", "activity.lock")},
            # Full bytes are checked by the codec. These exact identities detect
            # substitution at publication without reinterpreting a byte proof.
            "payload_identities": {name: _inventory_file_identity(target / name) for name in PAYLOADS},
            "checkout_identity": _inventory_file_identity(target / "checkout"),
            "attempt_read_set": attempt_read_set})
    result["attempts"] = observations
    if os.path.lexists(worktree):
        _identity(repo, worktree, branch, binding["head"])
        result["registration"] = engine.worktrees(repo).get(worktree.resolve())
        from workflow_protected_retention import _inventory_binding as protected_binding
        result["candidate_read_set"] = protected_binding(worktree)
    else:
        _successor_absence(repo, worktree, branch, binding["head"],
                           require_ref=os.path.lexists(root / "removed.json"))
    if os.path.lexists(root / "complete.json"):
        _successor_release_verified(run_dir, execution, coordinator, wave, row, binding)
    return result


def _inventory_file_identity(path):
    if not os.path.lexists(path):
        return None
    engine._reject_symlink_components(path, "retained inventory")
    value = path.lstat()
    if (value.st_uid != os.getuid() or not (stat.S_ISDIR(value.st_mode)
            or stat.S_ISREG(value.st_mode) and value.st_nlink == 1)):
        _fail("retained inventory path identity is unsafe")
    return (value.st_dev, value.st_ino, value.st_mode, value.st_uid,
            value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def successor_holds_physical_charge(run_dir, assignment):
    """One authoritative local-capacity predicate; absence alone never releases."""
    execution, wave_id, task_id = (assignment[key] for key in ("execution_id", "wave_id", "task_id"))
    archive = engine.execution_dir(run_dir, execution) / "retired-workers" / assignment["assignment_digest"]
    if not os.path.lexists(archive / SUCCESSOR):
        return False
    coordinator, wave, row, prepared, sealed = _sealed_context(run_dir, execution, wave_id, task_id)
    _, _, _, expected_archive, binding = _candidate_context(
        run_dir, execution, coordinator, wave, row, prepared, sealed)
    if expected_archive != archive or binding["assignment_digest"] != assignment["assignment_digest"]:
        _fail("protected successor capacity assignment changed")
    return not _successor_state(run_dir, execution, coordinator, wave, row, archive, binding, complete=False)["complete"]


def verify_protected_cleanup(run_dir, execution_id, rows):
    """Permit only complete, fresh, exactly bound protected worker diagnostics."""
    if not isinstance(rows, list):
        _fail("retained cleanup inventory is invalid")
    expected = []
    repo = _retirement_repository(run_dir, engine._load_coordinator(run_dir, execution_id), historical=True)
    registrations = engine.worktrees(repo)
    for original_path in (engine.execution_dir(run_dir, execution_id) / "assignments").glob("*/*.json"):
        original = read(original_path)
        assignment = read(engine.assignment_path(run_dir, execution_id, original["wave_id"], original["task_id"]))
        row = protected_disposition(run_dir, assignment)
        if row is not None:
            expected.append(row)
        elif (os.path.lexists(assignment["worktree"])
              or Path(assignment["worktree"]).resolve() in registrations
              or engine.local_branch_exists(repo, assignment["branch"])):
            _fail("retained cleanup includes an unqualified worker")
    if sorted(rows, key=digest) != sorted(expected, key=digest):
        _fail("retained cleanup does not match protected diagnostics")
    return True


def retire_sealed_revision_workers(run_dir, execution, *, verify_only=False):
    from agent_runtime import native_session_id
    from workflow_objectives import authorize_coordinator, _writers_quiescent
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    from workflow_reconcile import validate_retained_wave
    from workflow_revision import _read, _directory, _history_key
    from workflow_publication import _basis
    with engine._execution_transition_lock(run_dir, execution):
        coordinator = engine._load_coordinator(run_dir, execution)
        for wave_id in coordinator["wave_ids"]:
            wave = read(engine.wave_path(run_dir, execution, wave_id))
            if wave["status"] != "superseded":
                continue
            for kind in ("test", "design", "validation", "source"):
                revision = wave.get(kind + "_revision_id")
                if revision is None:
                    continue
                authorize_coordinator(run_dir, native_session_id())
                location = _directory(run_dir, execution, revision, kind)
                prepared = _read(location / "prepare.json", f"workflow/{kind}-revision-prepare-v1")
                sealed = _read(location / "sealed.json", f"workflow/{kind}-revision-sealed-v1")
                if (prepared["execution_id"] != execution or prepared["wave_id"] != wave_id
                        or prepared["revision_id"] != revision or sealed["revision_id"] != revision
                        or sealed["prepare_sha256"] != prepared["sha256"]
                        or sealed["sha256"] not in coordinator.get(_history_key(kind), [])
                        or prepared["basis_sha256"] == _basis(run_dir, execution)
                        or not engine._is_ancestor(_retirement_repository(run_dir, coordinator, historical=verify_only), sealed["head"],
                                                   coordinator["integration_head"])):
                    _fail("candidate retirement requires a sealed revision and fresh reviewed basis")
                retention = validate_retained_wave(run_dir, execution, wave)
                if (len(prepared["writers"]) != len(retention["assignments"])
                        or {item["task_id"] for item in prepared["writers"]}
                        != {item["task_id"] for item in retention["assignments"]}):
                    _fail("prepared revision writer set changed")
                pending = any(not any((engine.execution_dir(run_dir, execution) / "retired-workers" /
                                      row["assignment_digest"] / name).exists()
                                     for name in ("retired.json", "retained.json"))
                              for row in retention["assignments"])
                if pending:
                    if verify_only:
                        _fail("sealed revision candidates have not completed retirement")
                    if kind == "test":
                        from workflow_revision import _test_revision_isolation
                        try:
                            _test_revision_isolation(run_dir, execution, coordinator, wave_id,
                                                     sealed_retirement=sealed["sha256"])
                        except (OSError, ValueError, KeyError, TypeError, ArchiveIneligible) as error:
                            raise engine.ExecutionError("RETIREMENT_REQUIRED",
                                "isolated TEST retirement proof is incomplete or invalid") from error
                    else:
                        _writers_quiescent(run_dir)
                        require_released(run_dir)
                        require_quiescent(run_dir, execution)
                for row in retention["assignments"]:
                    try:
                        _retire(run_dir, execution, coordinator, wave, row, prepared, sealed, verify_only=verify_only)
                    except ArchiveIneligible as error:
                        raise engine.ExecutionError("RETIREMENT_REQUIRED", "published archive cannot change disposition") from error
        from workflow_current_retention import retain_workers
        retain_workers(run_dir, execution, verify_only=verify_only)
