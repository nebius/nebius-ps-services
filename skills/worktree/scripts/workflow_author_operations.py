"""Initial-TDD data custody; full admission and authentic terminal close are distinct.

The private preflight journal records real children through workflow_process.
It grants no candidate authority. Only a fully admitted same-invocation operation
may publish data, and its terminal native result is required before closure.
"""

if __name__ == "__main__":
    from workflow_runtime import dispatch
    dispatch(__file__)
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid

from workflow_state import WorkflowError, digest, read, stable, try_lock, write

SCHEMA = "workflow/initial-tdd-author-operation-v1"
SHA = re.compile(r"[0-9a-f]{64}\Z")
EXECUTION = re.compile(r"(?:SLICE|FEAT)-[0-9]{3,}\Z")
MAX_RECORD = 4 * 1024 * 1024
_CURRENT = ContextVar("initial_tdd_author_capability", default=None)
_SEAL = object()


@dataclass(frozen=True)
class _DataSubject:
    run: Path
    execution: str
    batch_sha256: str
    action: str
    paths: tuple
    seal: object


def _data_subject(run, execution, batch):
    # Callers are the authenticated pinned preflight and immutable close path.
    # This private object is not serialized or accepted from coordinator JSON.
    require(batch["action"] in {"apply", "capture"} and batch["paths"]
            and batch["paths"] == sorted(set(batch["paths"])), "invalid data-only author batch")
    return _DataSubject(run, execution, digest(batch), batch["action"], tuple(batch["paths"]), _SEAL)


def _subject_claims(subject, run, execution, owned):
    import workflow_execution as engine
    require(type(subject) is _DataSubject and subject.seal is _SEAL
            and subject.run == run and subject.execution == execution
            and subject.action in {"apply", "capture"} and SHA.fullmatch(subject.batch_sha256),
            "foreign or unbound data-only author subject")
    require(all(engine._path_allowed(name, owned) for name in subject.paths),
            "data batch escapes frozen initial-TDD claims")
    return tuple(engine.WriteClaim("exact", name) for name in subject.paths)


def require(value, message):
    if not value:
        raise WorkflowError("AUTHOR_CUSTODY_REQUIRED", message)


def _immutable(path, value):
    require(len(stable(value)) <= MAX_RECORD, "author record exceeds bound")
    if path.exists() or path.is_symlink():
        require(read(path) == value, "immutable author evidence changed")
    else:
        write(path, value, exclusive=True)


def _root(run):
    require(run == run.resolve(), "author run path is not canonical")
    return run / "author-operations"


def _identity(value):
    require(isinstance(value, str) and SHA.fullmatch(value), "invalid author operation identity")
    return value


def _managed_config_read(coordinator, location, command, options):
    """Exact existing managed-lease metadata reads; never a config editor."""
    if command != "config" or location not in {
            Path(coordinator["project_root"]), Path(coordinator["git_common_dir"]).parent}:
        return False
    from worktree_manager import CONFIG_FIELDS
    branch = coordinator["base_branch"]
    keys = {f"branch.{branch}.{name}" for name in (*CONFIG_FIELDS.values(),
        "worktreeSkillTaskLaneId", "worktreeSkillTaskLaneSourceRef", "worktreeSkillTaskLaneIncarnation")}
    if len(options) == 3 and options[:2] == ["--local", "--get"]:
        return options[2] in keys
    pattern = "^branch\\." + re.escape(branch) + "\\.(" + "|".join(
        re.escape(value.lower()) for value in CONFIG_FIELDS.values()) + ")$"
    return options == ["get", "--local", "--all", "--show-names", "--regexp", "--null", pattern]


class _PreflightRecorder:
    """Only existing owned-group lifecycle callbacks can complete child custody."""

    def __init__(self, authority):
        self.authority = authority
        self.sequence = 0
        self.body = False

    def workspace_run(self):
        self.authority.check()
        return self.authority.run_dir

    def _read(self, identity):
        return read(self.authority.root / "children" / (_identity(identity) + ".json"))

    def _write(self, identity, value, *, exclusive=False):
        self.authority.record("children/" + _identity(identity) + ".json", value, exclusive=exclusive)

    def prepare_anchor(self):
        require(not self.body, "the author data body cannot create a child")
        self.authority.check()
        self.sequence += 1
        require(self.sequence <= 4096, "author preflight child inventory exceeds bound")
        identity = digest({"operation_id": self.authority.operation_id, "sequence": self.sequence})
        self._write(identity, {"schema": "workflow/author-preflight-child-v1",
                              "operation_id": self.authority.operation_id,
                              "sequence": self.sequence, "identity": None,
                              "status": "planned", "commands": []}, exclusive=True)
        return identity

    def started(self, identity, pid):
        from workflow_author_native import observe_owned_process
        row = self._read(identity)
        require(row["status"] == "planned" and row["identity"] is None,
                "preflight child already has birth evidence")
        observed = observe_owned_process(pid)
        require(observed["pid"] == pid, "preflight child birth identity differs")
        self._write(identity, {**row, "identity": observed, "status": "running"})

    def command(self, identity, argv, cwd):
        row = self._read(identity)
        require(row["status"] == "running" and row["identity"] is not None,
                "preflight command has no original child custody")
        require(type(argv) is list and argv and argv[0] == "git"
                and all(type(arg) is str and "\0" not in arg for arg in argv),
                "author preflight permits canonical Git inspection only")
        position = 1
        location = Path.cwd() if cwd is None else Path(cwd)
        while position < len(argv):
            if argv[position] in {"-C", "-c"}:
                require(position + 1 < len(argv), "truncated Git inspection option")
                if argv[position] == "-C":
                    location = (location / argv[position + 1]).absolute()
                position += 2
            elif argv[position] in {"--no-pager", "--no-replace-objects", "--no-optional-locks"}:
                position += 1
            else:
                break
        require(position < len(argv), "Git inspection command is missing")
        command, options = argv[position], argv[position + 1:]
        from workflow_process import _is_git_inspection
        safe = _is_git_inspection(argv) and command != "config"
        if command == "config":
            prefix = read(self.authority.root / "intent.json")
            if prefix.get("schema") == "workflow/material-inspection-v1":
                from workflow_execution import _load_coordinator
                coordinator = _load_coordinator(self.authority.run_dir, prefix["execution_id"])
                safe |= _managed_config_read(coordinator, location, command, options)
        index = len(row["commands"])
        require(index < 4096, "preflight command inventory exceeds bound")
        observed_cwd = Path.cwd() if cwd is None else Path(cwd)
        require(observed_cwd == observed_cwd.resolve(), "preflight cwd contains a symlink")
        commands = [*row["commands"], {"argv_sha256": digest(argv), "cwd": str(observed_cwd),
                                       "status": "running" if safe else "rejected", "result": None}]
        self._write(identity, {**row, "commands": commands})
        # This is evidence of refusal before subprocess creation, never an exit
        # result or successful inspection. Original group cleanup still owns
        # the separate quiescent child transition.
        require(safe, "author preflight attempted a non-inspection Git operation")
        return index

    def result(self, identity, index, result):
        row = self._read(identity)
        require(type(index) is int and 0 <= index < len(row["commands"])
                and row["commands"][index]["status"] == "running", "preflight result identity changed")
        observation = {key: result[key] for key in ("exit_code", "stop_reason", "local_group_quiescent")}
        observation["streams"] = {name: {key: result[name][key] for key in ("bytes", "sha256", "complete")}
                                  for name in ("stdout", "stderr")}
        commands = list(row["commands"])
        commands[index] = {**commands[index], "status": "observed", "result": observation}
        self._write(identity, {**row, "commands": commands})

    def closed(self, identity):
        row = self._read(identity)
        require(row["status"] in {"planned", "running", "quiescent"}, "invalid preflight custody state")
        # Called only after the original still-owned group verifies absence.
        # Missing birth evidence still disqualifies successful preflight below.
        self._write(identity, {**row, "status": "quiescent"})

    def verify(self):
        rows = _children(self.authority.run_dir, self.authority.operation_id)
        require(len(rows) == self.sequence, "preflight child membership changed")
        return rows


@contextmanager
def _preflight(authority, intent):
    from workflow_process import _author_custody
    require(_author_custody.get() is None, "nested author preflight custody is unsupported")
    authority.record("intent.json", intent, exclusive=True)
    recorder = _PreflightRecorder(authority)
    token = _author_custody.set(recorder)
    try:
        yield recorder
    finally:
        _author_custody.reset(token)


@contextmanager
def _closure_inspection(run, intent, session, *, recovery=None):
    """Fresh close checks have their own custody; original body proof is frozen."""
    from workflow_objectives import _authorize_preflight_custody
    from workflow_author_native import self_process_identity
    identity = digest({"parent_operation": intent["operation_id"], "nonce": uuid.uuid4().hex})
    authority = _authorize_preflight_custody(run, session, identity)
    prefix = {"schema": "workflow/author-closure-inspection-v1", "operation_id": identity,
              "parent_operation": intent["operation_id"], "execution_id": intent["execution_id"],
              "session": session, "owner": self_process_identity()}
    if recovery is not None:
        prefix["recovery"] = recovery
        from workflow_author_recovery import verify_inspection
        verify_inspection(run, intent, prefix)
    with _preflight(authority, prefix) as recorder:
        try:
            yield recorder
            _finish_inspection(recorder)
        except BaseException as error:
            if not (authority.root / "outcome.json").exists():
                authority.record("outcome.json", {"status": "failed", "error_type": type(error).__name__}, exclusive=True)
            raise


def _finish_inspection(recorder):
    children = recorder.verify()
    value = {"status": "observed", "children": children}
    path = recorder.authority.root / "outcome.json"
    if path.exists():
        require(read(path) == value, "closure inspection changed after publication")
    else:
        recorder.authority.record("outcome.json", value, exclusive=True)
    return {"operation_id": recorder.authority.operation_id, "outcome_sha256": digest(value)}


def _verify_inspection(run, intent, proof):
    require(type(proof) is dict and set(proof) == {"operation_id", "outcome_sha256"},
            "author closure inspection is missing")
    directory = _root(run) / "preflight" / _identity(proof["operation_id"])
    prefix, outcome = read(directory / "intent.json"), read(directory / "outcome.json")
    require(prefix.get("schema") == "workflow/author-closure-inspection-v1"
            and prefix.get("operation_id") == proof["operation_id"]
            and prefix.get("parent_operation") == intent["operation_id"]
            and prefix.get("execution_id") == intent["execution_id"]
            and (prefix.get("session") == intent["session"] or prefix.get("recovery") is not None)
            and outcome == {"status": "observed", "children": _children(run, proof["operation_id"])}
            and digest(outcome) == proof["outcome_sha256"], "author closure inspection ancestry changed")
    if prefix.get("recovery") is not None:
        from workflow_author_recovery import verify_inspection
        verify_inspection(run, intent, prefix)


def selection(run):
    pointer = _root(run) / "pending.json"
    if not pointer.exists() and not pointer.is_symlink():
        return None
    value = read(pointer)
    require(set(value) == {"operation_id"}, "author pending selector is malformed")
    identity = _identity(value["operation_id"])
    directory = _root(run) / identity
    intent, state = read(directory / "intent.json"), read(directory / "state.json")
    require(intent.get("schema") == SCHEMA and intent.get("run_dir") == str(run)
            and intent.get("operation_id") == identity and state.get("operation_id") == identity
            and identity == digest({"run_dir": str(run), "execution_id": intent.get("execution_id"),
                                    "batch_sha256": intent.get("batch_sha256"), "nonce": intent.get("nonce")})
            and state.get("status") in {"prepared", "running", "body_finished", "interrupted", "closed"},
            "author pending ancestry is invalid")
    if state["status"] == "closed":
        receipt = read(directory / "closed.json")
        require(digest(receipt) == state.get("closed_sha256")
                and receipt.get("intent_sha256") == digest(intent), "author close receipt changed")
    return intent, state


@contextmanager
def _locks(run, execution, identity):
    require(EXECUTION.fullmatch(execution), "invalid author execution")
    with ExitStack() as locks:
        locks.enter_context(try_lock(_root(run) / "preflight" / _identity(identity), "custody.lock"))
        locks.enter_context(try_lock(run / "execution" / execution))
        locks.enter_context(try_lock(run.parent))
        yield


def guard_mutation(run, action, target=None):
    """Called under the existing P lock at the actual canonical effect owner."""
    if action in {"authoring", "plan"}:
        from workflow_workspace import guard_paths
        record = read(run / "run.json")
        if record.get("automatic_outer"):
            import workflow_projects as projects
            row = projects.get(run)
            if row is not None and row["state"] == "allocated":
                guard_paths(run, Path(record["project_root"]))
    from workflow_material_adoption import guard_participant, PARTICIPANTS
    material_action = "admission" if action in {"heartbeat", "verification", "delivery"} else action
    require(material_action in PARTICIPANTS, "unknown author custody participant")
    guard_participant(run, material_action)
    _guard_preflights(run)
    pending = selection(run)
    if pending is None or pending[1]["status"] == "closed":
        return
    intent, state = pending
    if _CURRENT.get() == (_SEAL, run, intent["operation_id"]) and action == "authoring":
        require(state["status"] == "running", "author data capability has no running operation")
        return
    execution = target[0] if isinstance(target, tuple) else target
    require(execution is not None and execution != intent["execution_id"],
            "selected author custody excludes this mutation")
    require(action in {"admission", "heartbeat", "verification", "delivery", "plan", "composition", "authoring"},
            "pending author custody excludes shared authority changes")
    if action in {"heartbeat", "plan"}:
        return
    import workflow_execution as engine
    selected = read(engine.coordinator_path(run, intent["execution_id"]))
    require(digest(selected) == intent["coordinator_sha256"], "pending author coordinator changed")
    plan = Path(selected["plan_path"])
    require(hashlib.sha256(plan.read_bytes()).hexdigest() == intent["plan_sha256"],
            "pending author plan changed")
    from workflow_tdd_authoring import claims
    _current_code(intent)
    tasks = engine.parse_locked_plan(plan.read_text())
    batch = _batch(run, intent["batch_path"], intent["batch_sha256"])
    subject = _data_subject(run, intent["execution_id"], batch)
    exact = _subject_claims(subject, run, intent["execution_id"], claims(plan.read_text(), selected["project_scope"]))
    author = replace(tasks[0], write_claims=exact, conflict_domains=(), ownership_complete=True)
    peer = read(engine.coordinator_path(run, execution))
    checkout = Path(selected["integration_worktree"])
    require(checkout != Path(peer["integration_worktree"])
            and not checkout.is_relative_to(run / "worktrees" / execution / "waves"),
            "peer admission shares the author integration or intended worker checkout")
    if isinstance(target, tuple) and len(target) == 3:
        proposed = [engine._task_plan_from_state(read(engine.task_path(run, *target)))]
        assignment = engine.assignment_path(run, *target)
        if assignment.exists() or assignment.is_symlink():
            require(Path(read(assignment)["worktree"]) != checkout, "peer worker shares the author checkout")
    else:
        proposed = engine.parse_locked_plan(Path(peer["plan_path"]).read_text())
    require(not any(engine.tasks_conflict(author, task) for task in proposed),
            "peer mutation overlaps pending initial TDD author claims")


def _guard_preflights(run):
    """A crashed inspection must not strand an unaccounted child behind a writer."""
    from workflow_process import _author_custody
    active = _author_custody.get()
    root = _root(run) / "preflight"
    if not root.exists() and not root.is_symlink():
        return
    require(root == root.resolve() and root.is_dir(), "unsafe preflight inventory")
    directories = list(root.iterdir())
    require(len(directories) <= 4096, "preflight inventory exceeds bound")
    for directory in directories:
        _identity(directory.name)
        require(directory == directory.resolve() and directory.is_dir(), "unsafe preflight member")
        if isinstance(active, _PreflightRecorder) and active.authority.root == directory:
            continue
        children = directory / "children"
        if children.exists() or children.is_symlink():
            _children(run, directory.name, quiescence_only=True)


def _git_reader(checkout):
    from workflow_process import _git_completed
    from workflow_state import git_environment
    def command(arguments):
        result = _git_completed(["git", "-C", str(checkout), *arguments], timeout=30,
                                env={**git_environment(checkout), "GIT_OPTIONAL_LOCKS": "0"}, check=True)
        return result.stdout
    return command


def _candidate(checkout, claims, paths):
    """Canonical index/membership proof plus all proposed data preimages."""
    from workflow_material_adoption_git import (snapshot, _names, _read_regular,
        _allowed, _tree, parse_index, INDEX_LIMIT, FILE_LIMIT, relative)
    command = _git_reader(checkout)
    changed = _names(command(["diff", "--name-only", "--no-renames", "-z", "HEAD"]))
    untracked = _names(command(["ls-files", "--others", "--exclude-standard", "-z"]))
    actual = sorted(changed | untracked)
    if actual:
        value = snapshot(checkout, actual, claims, command, required_count=None)
    else:
        git_dir = Path(command(["rev-parse", "--absolute-git-dir"]).decode().strip())
        raw, mode = _read_regular(git_dir / "index", root=git_dir, limit=INDEX_LIMIT)
        entries = parse_index(raw)
        require(entries == _tree(command(["ls-tree", "-rz", "HEAD"])), "author index is not HEAD-equivalent")
        scopes = [":(literal)" + claim["path"] for claim in claims]
        require(not command(["ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", *scopes]),
                "initial TDD claims contain ignored input")
        value = {"head": command(["rev-parse", "HEAD"]).decode().strip(),
                 "index_sha256": hashlib.sha256(raw).hexdigest(), "index_mode": mode,
                 "index_entries": entries, "files": {}}
    targets = {}
    for name in paths:
        relative(name)
        require(_allowed(name, claims), "author batch escapes frozen claims")
        path = checkout / name
        if path.exists() or path.is_symlink():
            data, mode = _read_regular(path, root=checkout, limit=FILE_LIMIT)
            targets[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "mode": mode}
        else:
            require(path.parent.is_dir() and path.parent == path.parent.resolve(),
                    "author batch requires preexisting safe parent directories")
            targets[name] = None
    return {**value, "targets": targets}


def _batch(run, path, expected):
    path = Path(path)
    require(path.is_absolute() and path.is_relative_to(run / "context")
            and path == path.resolve() and SHA.fullmatch(str(expected)), "unsafe author batch reference")
    value = read(path)
    require(digest(value) == expected and set(value) == {"schema", "action", "nonce", "paths", "changes"}
            and value["schema"] == "workflow/initial-tdd-author-batch-v1"
            and value["action"] in {"capture", "apply"}
            and re.fullmatch(r"[0-9a-f]{32}", str(value["nonce"])), "author batch identity is invalid")
    paths = value["paths"]
    require(type(paths) is list and 0 < len(paths) <= 256 and all(type(name) is str for name in paths)
            and paths == sorted(set(paths)), "author batch paths must be bounded, sorted and unique")
    require(type(value["changes"]) is dict and set(value["changes"]) <= set(paths), "author batch changes are foreign")
    require(bool(value["changes"]) == (value["action"] == "apply"), "author action and changes disagree")
    total = 0
    for row in value["changes"].values():
        require(type(row) is dict and set(row) == {"base64", "sha256", "mode"}
                and type(row["base64"]) is str and row["mode"] in {0o600, 0o644, 0o700, 0o755},
                "author file replacement is malformed")
        try:
            data = base64.b64decode(row["base64"], validate=True)
        except (ValueError, TypeError) as error:
            raise WorkflowError("AUTHOR_CUSTODY_REQUIRED", "author bytes are not canonical base64") from error
        require(base64.b64encode(data).decode() == row["base64"]
                and hashlib.sha256(data).hexdigest() == row["sha256"], "author file bytes changed")
        total += len(data)
        require(len(data) <= 8 * 1024 * 1024 and total <= 16 * 1024 * 1024, "author batch exceeds byte bounds")
    return value


def _preflight_inputs(run, execution, batch, session):
    from workflow_objectives import authorize_coordinator
    from workflow_tdd_authoring import _observe_data_batch
    import workflow_execution as engine
    from workflow_impact import _identity_files, _basis_path
    owned, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
    observation = _observe_data_batch(run, execution, _data_subject(run, execution, batch), session=session)
    coordinator = read(engine.coordinator_path(run, execution))
    checkout = Path(observation["checkout"])
    candidate = _candidate(checkout, observation["write_claims"], batch["paths"])
    if batch["action"] == "capture":
        require(set(candidate["files"]) == set(batch["paths"]), "capture must name all current authored files")
    return {"run": owned, "objective": objective, "coordinator": coordinator,
            "observation": {k: v for k, v in observation.items() if k != "observed_at"},
            "basis_pointer": read(_basis_path(run, execution)),
            "helpers": _identity_files(Path(coordinator["selected_project_root"]), owner=owned["owner"]),
            "candidate": candidate}


def _authority(value):
    # Fresh observe still checks every current peer against the frozen claims.
    # Disjoint peer membership may progress while native terminal proof arrives;
    # it is not selected-candidate authority and must not deadlock closure.
    return {**{k: v for k, v in value.items() if k not in {"candidate", "observation"}},
            "observation": {k: v for k, v in value["observation"].items() if k != "peer_writers"}}


@dataclass
class _AuthorOperation:
    run: Path
    execution: str
    identity: str
    batch: dict
    intent: dict
    recorder: _PreflightRecorder
    seal: object


@contextmanager
def begin(run, execution, batch_path, batch_sha256, *, session):
    """Admit a single pinned invocation; never replay an earlier data body."""
    from workflow_objectives import _authorize_preflight_custody
    from workflow_author_native import self_process_identity, invocation_digest
    batch = _batch(run, batch_path, batch_sha256)
    identity = digest({"run_dir": str(run), "execution_id": execution,
                       "batch_sha256": batch_sha256, "nonce": batch["nonce"]})
    authority = _authorize_preflight_custody(run, session, identity)
    owner = self_process_identity()
    executable = Path(sys.executable).resolve()
    source = Path(__file__).resolve()
    invocation = {"argv": [str(executable), "-B", str(source), "run", "--run-dir", str(run),
                           "--execution", execution, "--batch", str(batch_path), "--batch-sha256", batch_sha256],
                  "cwd": str(run), "operation_id": identity, "nonce": batch["nonce"],
                  "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                  "executable_sha256": hashlib.sha256(executable.read_bytes()).hexdigest()}
    require(sys.argv == invocation["argv"][2:] and Path.cwd() == run,
            "author effects require the exact pinned owner invocation")
    with _locks(run, execution, identity):
        from workflow_hq import require_execution_ready
        require_execution_ready(run)
        authority.check()
        guard_mutation(run, "authoring", execution)
        prior = selection(run)
        require(prior is None or prior[1]["status"] == "closed", "another author operation is still pending")
        require(not (_root(run) / identity).exists(), "original author operation cannot be replayed")
        prefix = {"schema": "workflow/author-preflight-v1", "operation_id": identity,
                  "execution_id": execution, "session": session, "owner": owner,
                  "invocation": invocation, "invocation_sha256": invocation_digest(invocation)}
        with _preflight(authority, prefix) as recorder:
            try:
                inputs = _preflight_inputs(run, execution, batch, session)
                children = recorder.verify()
                intent = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution,
                          "operation_id": identity, "nonce": batch["nonce"], "session": session,
                          "owner": owner, "invocation": invocation, "batch_path": str(batch_path),
                          "batch_sha256": batch_sha256, "inputs": inputs,
                          "coordinator_sha256": digest(inputs["coordinator"]),
                          "plan_sha256": inputs["coordinator"]["plan_digest"],
                          "claims": inputs["observation"]["write_claims"], "preflight_children": children}
                directory = _root(run) / identity
                _immutable(directory / "intent.json", intent)
                write(directory / "state.json", {"operation_id": identity, "status": "prepared"}, exclusive=True)
                write(_root(run) / "pending.json", {"operation_id": identity})
                authority.record("outcome.json", {"status": "admitted", "intent_sha256": digest(intent),
                                                   "children": children}, exclusive=True)
                yield _AuthorOperation(run, execution, identity, batch, intent, recorder, _SEAL)
            except BaseException as error:
                # No erased history or automatic body retry. A failed preflight
                # may retain unknown children and must be closed authentically.
                if not (authority.root / "outcome.json").exists():
                    authority.record("outcome.json", {"status": "failed", "error_type": type(error).__name__},
                                     exclusive=True)
                raise


def _publish_data(checkout, name, before, replacement):
    """Bounded data-only publication, with no command or project import path."""
    from workflow_material_adoption_git import _read_regular, FILE_LIMIT, relative
    relative(name)
    path = checkout / name
    parent = path.parent
    require(parent == parent.resolve(), "author file parent changed")
    parent_before = parent.stat()
    descriptor = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temporary = ".author-" + uuid.uuid4().hex
    try:
        opened = os.fstat(descriptor)
        require((opened.st_dev, opened.st_ino) == (parent_before.st_dev, parent_before.st_ino)
                and opened.st_uid == os.getuid() and not opened.st_mode & 0o022, "unsafe author parent")
        if before is None:
            require(not path.exists() and not path.is_symlink(), "new author file appeared")
        else:
            data, mode = _read_regular(path, root=checkout, limit=FILE_LIMIT)
            require({"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "mode": mode} == before,
                    "author file preimage changed")
        data = base64.b64decode(replacement["base64"], validate=True)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=descriptor)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), replacement["mode"])
            os.fsync(stream.fileno())
        require((parent.stat().st_dev, parent.stat().st_ino) == (opened.st_dev, opened.st_ino),
                "author directory binding changed")
        os.replace(temporary, path.name, src_dir_fd=descriptor, dst_dir_fd=descriptor)
        os.fsync(descriptor)
    finally:
        try:
            os.unlink(temporary, dir_fd=descriptor)
        except FileNotFoundError:
            pass
        os.close(descriptor)


def apply_batch(operation):
    from workflow_author_native import self_process_identity
    require(isinstance(operation, _AuthorOperation) and operation.seal is _SEAL
            and self_process_identity() == operation.intent["owner"], "author body has no original live capability")
    run, identity, intent = operation.run, operation.identity, operation.intent
    require(selection(run) == (intent, {"operation_id": identity, "status": "prepared"}),
            "author body already started or its selector changed")
    require(_batch(run, intent["batch_path"], intent["batch_sha256"]) == operation.batch,
            "frozen batch changed")
    fresh = _preflight_inputs(run, operation.execution, operation.batch, intent["session"])
    require(fresh == intent["inputs"], "author authority or complete candidate CAS changed")
    operation.recorder.verify()
    directory = _root(run) / identity
    write(directory / "state.json", {"operation_id": identity, "status": "running"})
    token = _CURRENT.set((_SEAL, run, identity))
    operation.recorder.body = True
    try:
        checkout = Path(intent["inputs"]["observation"]["checkout"])
        for index, (name, replacement) in enumerate(sorted(operation.batch["changes"].items())):
            before = intent["inputs"]["candidate"]["targets"][name]
            _immutable(directory / "files" / f"{index:04d}.intent.json",
                       {"name": name, "before": before, "after_sha256": replacement["sha256"],
                        "after_mode": replacement["mode"]})
            _publish_data(checkout, name, before, replacement)
            _immutable(directory / "files" / f"{index:04d}.complete.json", {"name": name, "sha256": replacement["sha256"]})
    except BaseException:
        write(directory / "state.json", {"operation_id": identity, "status": "interrupted"})
        raise
    finally:
        operation.recorder.body = False
        _CURRENT.reset(token)
    after = _preflight_inputs(run, operation.execution, operation.batch, intent["session"])
    require({k: v for k, v in after.items() if k != "candidate"}
            == {k: v for k, v in fresh.items() if k != "candidate"}, "author authority changed after body")
    require(after["candidate"]["index_sha256"] == fresh["candidate"]["index_sha256"], "author body changed index")
    _preserved_candidate(fresh["candidate"], after["candidate"], operation.batch)
    if operation.batch["action"] == "capture":
        require(after["candidate"] == fresh["candidate"], "unchanged capture changed its candidate")
    for name, replacement in operation.batch["changes"].items():
        require(after["candidate"]["targets"][name] == {"sha256": replacement["sha256"],
                    "mode": replacement["mode"], "bytes": len(base64.b64decode(replacement["base64"]))},
                "author published bytes differ from frozen replacement")
    body = {"schema": "workflow/author-body-v1", "operation_id": identity, "nonce": intent["nonce"],
            "outcome": "captured" if operation.batch["action"] == "capture" else "applied",
            "candidate": after["candidate"], "children": operation.recorder.verify(),
            "provenance": "preexisting_retained_candidate" if operation.batch["action"] == "capture" else "bounded_author_batch"}
    _immutable(directory / "body.json", body)
    result = {"status": "body_finished", "operation_id": identity, "nonce": intent["nonce"],
              "outcome": body["outcome"], "body_sha256": digest(body)}
    _immutable(directory / "result.json", result)
    write(directory / "state.json", {"operation_id": identity, "status": "body_finished"})
    return result


def _children(run, identity, *, quiescence_only=False):
    """Strict proof by default; guard inventory may recognize closed refusals."""
    require(type(quiescence_only) is bool, "invalid preflight custody inspection mode")
    root = _root(run) / "preflight" / _identity(identity)
    directory = root / "children"
    if not directory.exists() and not directory.is_symlink():
        return []
    require(directory == directory.resolve() and directory.is_dir(), "unsafe author child directory")
    paths = sorted(directory.iterdir())
    require(len(paths) <= 4096, "author child inventory exceeds bound")
    rows, sequences = [], []
    for path in paths:
        child = read(path)
        sequence = child.get("sequence")
        birth = child.get("identity")
        require(set(child) == {"schema", "operation_id", "sequence", "status", "identity", "commands"}
                and child.get("schema") == "workflow/author-preflight-child-v1"
                and child.get("operation_id") == identity and type(sequence) is int
                and path.stem == digest({"operation_id": identity, "sequence": sequence})
                and child.get("status") == "quiescent" and type(birth) is dict
                and set(birth) == {"pid", "boot_id", "start_identity"}
                and type(birth["pid"]) is int and birth["pid"] > 0
                and all(type(birth[key]) is str and 0 < len(birth[key]) <= 256
                        for key in ("boot_id", "start_identity"))
                and path.suffix == ".json" and type(child.get("commands")) is list
                and len(child["commands"]) <= 4096
                and all(set(row) == {"argv_sha256", "cwd", "status", "result"}
                        and SHA.fullmatch(str(row.get("argv_sha256")))
                        and type(row.get("cwd")) is str and row["cwd"].startswith("/")
                        and ((row.get("status") == "observed" and isinstance(row.get("result"), dict))
                             or (quiescence_only and row.get("status") == "rejected" and row.get("result") is None))
                        for row in child["commands"]), "original preflight child custody is unresolved")
        for command in child["commands"]:
            if command["status"] == "rejected":
                continue
            result = command["result"]
            require(set(result) == {"exit_code", "stop_reason", "local_group_quiescent", "streams"}
                    and (result["exit_code"] is None or type(result["exit_code"]) is int)
                    and type(result["stop_reason"]) is str and result["stop_reason"]
                    and type(result["local_group_quiescent"]) is bool
                    and type(result["streams"]) is dict and set(result["streams"]) == {"stdout", "stderr"},
                    "preflight command termination is unproven")
            # The authenticated child row requires the original group's final
            # verify_absent. Intermediate commands may retain that live anchor.
            for stream in result["streams"].values():
                require(type(stream) is dict and set(stream) == {"bytes", "sha256", "complete"}
                        and type(stream["bytes"]) is int and stream["bytes"] >= 0
                        and SHA.fullmatch(str(stream["sha256"])) and stream["complete"] is True,
                        "preflight command output is incomplete")
        sequences.append(sequence)
        rows.append({"path": path.name, "sha256": digest(child)})
    require(sorted(sequences) == list(range(1, len(paths) + 1)), "author child sequence membership changed")
    return rows


def _preserved_candidate(before, after, batch):
    """Any non-batch candidate/index change is foreign, including a new path."""
    require({k: v for k, v in before.items() if k not in {"files", "targets"}}
            == {k: v for k, v in after.items() if k not in {"files", "targets"}},
            "author candidate HEAD/index changed")
    changes = set(batch["changes"])
    require({k: v for k, v in before["files"].items() if k not in changes}
            == {k: v for k, v in after["files"].items() if k not in changes},
            "non-batch authored files changed")
    require({k: v for k, v in before["targets"].items() if k not in changes}
            == {k: v for k, v in after["targets"].items() if k not in changes},
            "non-batch target preimages changed")


def _native(run, intent, result, reference):
    from workflow_author_native import verify_exec_terminal
    require(result.get("operation_id") == intent["operation_id"] and result.get("nonce") == intent["nonce"],
            "author result does not belong to its original invocation")
    return verify_exec_terminal(reference, session=intent["session"],
                                expected_invocation={**intent["invocation"], "result_sha256": digest(result)})


def _current_code(intent):
    invocation = intent["invocation"]
    executable, source = Path(invocation["argv"][0]), Path(invocation["argv"][2])
    require(source == Path(__file__).resolve() and executable == executable.resolve()
            and hashlib.sha256(source.read_bytes()).hexdigest() == invocation["source_sha256"]
            and hashlib.sha256(executable.read_bytes()).hexdigest() == invocation["executable_sha256"],
            "original author executable or source changed before closure")


def _publish_closure(run, intent, receipt):
    """Complete the exact receipt-before-state cut without replacing evidence."""
    directory = _root(run) / intent["operation_id"]
    path = directory / "closed.json"
    if path.exists():
        retained = read(path)
        # A later inspection has separate child custody. It cannot replace the
        # first successful inspection which already issued this close receipt.
        require(retained == {**receipt, "close_preflight": retained.get("close_preflight")},
                "published closure differs from the original terminal/candidate")
        _verify_inspection(run, intent, retained.get("close_preflight"))
        receipt = retained
    else:
        _immutable(path, receipt)
    write(directory / "state.json", {"operation_id": intent["operation_id"], "status": "closed",
                                      "closed_sha256": digest(receipt)})
    return receipt


def close(run, operation_id, native_ref, *, session):
    """Close original successful data custody, never infer a native termination."""
    from workflow_objectives import authorize_coordinator
    directory = _root(run) / _identity(operation_id)
    intent = read(directory / "intent.json")
    require(intent.get("schema") == SCHEMA and intent.get("run_dir") == str(run)
            and intent.get("operation_id") == operation_id, "foreign author close request")
    with _locks(run, intent["execution_id"], operation_id):
        with _closure_inspection(run, intent, session) as inspection:
            authorize_coordinator(run, session, owner="agentic-sdlc")
            state = read(directory / "state.json")
            if state.get("status") == "closed":
                return verify_closed(run, intent["execution_id"], operation_id)
            require(selection(run) == (intent, state) and state.get("status") == "body_finished",
                    "interrupted author effects require original-operation reconciliation")
            _current_code(intent)
            batch = _batch(run, intent["batch_path"], intent["batch_sha256"])
            current = _preflight_inputs(run, intent["execution_id"], batch, session)
            body, result = read(directory / "body.json"), read(directory / "result.json")
            require(current["candidate"] == body["candidate"]
                    and _authority(current) == _authority(intent["inputs"]),
                    "author close candidate or authority changed")
            require(result.get("body_sha256") == digest(body) and body.get("operation_id") == operation_id
                    and body.get("nonce") == intent["nonce"] and body["children"] == _children(run, operation_id),
                    "original body/preflight proof changed")
            native = _native(run, intent, result, native_ref)
            require(native["exit_code"] == 0, "nonzero native exit cannot certify successful authoring")
            receipt = {"schema": "workflow/initial-tdd-author-closed-v1", "operation_id": operation_id,
                       "execution_id": intent["execution_id"], "intent_sha256": digest(intent),
                       "body_sha256": digest(body), "result_sha256": digest(result), "native_reference": native_ref,
                       "native": native, "close_preflight": _finish_inspection(inspection), "children": body["children"], "body_outcome": body["outcome"],
                       "candidate_sha256": digest(body["candidate"]), "provenance": body["provenance"]}
            return _publish_closure(run, intent, receipt)


def verify_closed(run, execution, operation_id):
    """Authenticate immutable closure history, without granting current admission."""
    directory = _root(run) / _identity(operation_id)
    intent, state = read(directory / "intent.json"), read(directory / "state.json")
    receipt, body, result = (read(directory / name) for name in ("closed.json", "body.json", "result.json"))
    require(intent.get("schema") == SCHEMA and intent.get("run_dir") == str(run)
            and intent.get("execution_id") == execution and intent.get("operation_id") == operation_id
            and state == {"operation_id": operation_id, "status": "closed", "closed_sha256": digest(receipt)}
            and receipt.get("schema") == "workflow/initial-tdd-author-closed-v1"
            and receipt.get("operation_id") == operation_id and receipt.get("execution_id") == execution
            and receipt.get("intent_sha256") == digest(intent) and receipt.get("body_sha256") == digest(body)
            and receipt.get("result_sha256") == digest(result)
            and receipt.get("candidate_sha256") == digest(body["candidate"])
            and receipt.get("body_outcome") == body["outcome"]
            and receipt.get("provenance") == body["provenance"]
            and receipt.get("children") == body["children"] == _children(run, operation_id),
            "author closure history changed")
    _verify_inspection(run, intent, receipt.get("close_preflight"))
    require(_native(run, intent, result, receipt["native_reference"]) == receipt["native"],
            "original native terminal evidence changed")
    require((receipt["native"]["exit_code"] != 0) == (receipt.get("failed_terminal") is True)
            and (receipt.get("failed_terminal") is True or body["outcome"] in {"captured", "applied"}),
            "author terminal disposition changed")
    return receipt


def reconcile(run, operation_id, native_ref, *, session):
    """Close a caught failed invocation without replaying or restoring its data.

    Abrupt death without the original complete native result remains unresolved.
    A terminal call is not proof that an unknown descendant is absent.
    """
    from workflow_objectives import authorize_coordinator
    directory = _root(run) / _identity(operation_id)
    intent = read(directory / "intent.json")
    require(intent.get("schema") == SCHEMA and intent.get("run_dir") == str(run)
            and intent.get("operation_id") == operation_id, "foreign author reconciliation")
    with _locks(run, intent["execution_id"], operation_id):
        with _closure_inspection(run, intent, session) as inspection:
            authorize_coordinator(run, session, owner="agentic-sdlc")
            state = read(directory / "state.json")
            if state.get("status") == "closed":
                return verify_closed(run, intent["execution_id"], operation_id)
            require(selection(run) == (intent, state) and state["status"] in
                    {"prepared", "running", "interrupted", "body_finished"}, "author reconciliation lost selection")
            _current_code(intent)
            result = read(directory / "result.json")
            native = _native(run, intent, result, native_ref)
            require(native["exit_code"] != 0 and result.get("status") in {"failed", "body_finished"},
                    "failed author reconciliation requires the original nonzero terminal")
            batch = _batch(run, intent["batch_path"], intent["batch_sha256"])
            current = _preflight_inputs(run, intent["execution_id"], batch, session)
            require(_authority(current) == _authority(intent["inputs"]),
                    "failed author authority changed")
            before, after = intent["inputs"]["candidate"], current["candidate"]
            _preserved_candidate(before, after, batch)
            effects = {}
            for name, replacement in batch["changes"].items():
                observed = after["targets"][name]
                expected = {"sha256": replacement["sha256"], "mode": replacement["mode"],
                            "bytes": len(base64.b64decode(replacement["base64"]))}
                require(observed in (before["targets"][name], expected),
                        "failed author candidate is neither original nor its exact replacement")
                effects[name] = "published" if observed == expected else "unchanged"
            children = _children(run, operation_id)
            body = {"schema": "workflow/author-body-v1", "operation_id": operation_id,
                    "nonce": intent["nonce"], "outcome": "failed", "candidate": after,
                    "children": children, "provenance": "failed_original_invocation", "effects": effects}
            # A successful body receipt may already exist if the process failed
            # after publication. Retain it; the closure still records failure.
            body_path = directory / "body.json"
            if body_path.exists():
                body = read(body_path)
                require(body["candidate"] == after and body["children"] == children
                        and body.get("operation_id") == operation_id, "published body evidence changed")
            else:
                _immutable(body_path, body)
            receipt = {"schema": "workflow/initial-tdd-author-closed-v1", "operation_id": operation_id,
                       "execution_id": intent["execution_id"], "intent_sha256": digest(intent),
                       "body_sha256": digest(body), "result_sha256": digest(result), "native_reference": native_ref,
                       "native": native, "close_preflight": _finish_inspection(inspection), "children": children, "body_outcome": body["outcome"],
                       "candidate_sha256": digest(after), "provenance": body["provenance"],
                       "failed_terminal": True, "retained_effects": effects}
            return _publish_closure(run, intent, receipt)


def _failed_result(run, execution, batch_path, batch_sha256, error):
    """Original invocation output only; this cannot close or authorize a retry."""
    batch = _batch(run, batch_path, batch_sha256)
    identity = digest({"run_dir": str(run), "execution_id": execution,
                       "batch_sha256": batch_sha256, "nonce": batch["nonce"]})
    directory = _root(run) / identity
    result = {"status": "failed", "operation_id": identity, "nonce": batch["nonce"],
              "code": getattr(error, "code", "AUTHOR_INVOCATION_FAILED"), "error_type": type(error).__name__}
    if (directory / "intent.json").exists():
        with _locks(run, execution, identity):
            from workflow_author_native import self_process_identity
            from agent_runtime import native_session_id
            intent = read(directory / "intent.json")
            require(intent.get("schema") == SCHEMA and intent.get("operation_id") == identity
                    and intent.get("run_dir") == str(run) and intent.get("execution_id") == execution
                    and intent.get("session") == native_session_id()
                    and intent.get("owner") == self_process_identity()
                    and sys.argv == intent["invocation"]["argv"][2:]
                    and Path.cwd() == run, "failed output is not owned by the original invocation")
            require(selection(run)[0] == intent and selection(run)[1]["status"] != "closed",
                    "failed output cannot rewrite closed or foreign custody")
            if (directory / "result.json").exists():
                return read(directory / "result.json")
            _immutable(directory / "result.json", result)
            write(directory / "state.json", {"operation_id": identity, "status": "interrupted"})
    return result


def main():
    import argparse
    from workflow_state import _load_skill_support
    _load_skill_support("runtime", __file__, "worktree/scripts/workflow_author_operations.py")
    from agent_runtime import native_session_id
    parser = argparse.ArgumentParser(description="Coordinator-only bounded initial-TDD data custody", allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    body = sub.add_parser("run", help="Admit and apply one exact pinned data batch; never replay", allow_abbrev=False)
    body.add_argument("--run-dir", type=Path, required=True)
    body.add_argument("--execution", required=True)
    body.add_argument("--batch", type=Path, required=True)
    body.add_argument("--batch-sha256", required=True)
    for action in ("close", "reconcile"):
        selected = sub.add_parser(action, help="Verify original terminal evidence and close exact custody", allow_abbrev=False)
        selected.add_argument("--run-dir", type=Path, required=True)
        selected.add_argument("--operation", required=True)
        selected.add_argument("--native-reference", type=Path, required=True)
    args = parser.parse_args()
    session = native_session_id()
    require(session is not None, "native coordinator identity is unavailable")
    if args.action == "run":
        try:
            with begin(args.run_dir, args.execution, args.batch, args.batch_sha256, session=session) as operation:
                result = apply_batch(operation)
        except BaseException as error:
            result = _failed_result(args.run_dir, args.execution, args.batch, args.batch_sha256, error)
            print(json.dumps(result, sort_keys=True))
            return 1
    else:
        operation = close if args.action == "close" else reconcile
        result = operation(args.run_dir, args.operation, read(args.native_reference), session=session)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    # Cross-owner imports must share this operation's exact private identities.
    from workflow_author_operations import main as canonical_main
    raise SystemExit(canonical_main())
