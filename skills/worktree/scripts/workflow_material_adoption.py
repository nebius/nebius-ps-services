"""Private material-input adoption custody and normal-owner stage primitives.

The integration owner must authenticate current authority, author termination,
the full cohort and every participant before this module may open a transaction.
The source-owned integration adapter authenticates this boundary before state.
"""
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
import re

from workflow_state import WorkflowError, digest, read, stable, try_lock, write

SCHEMA = "workflow/material-adoption-v1"
SHA = re.compile(r"[0-9a-f]{64}\Z")
EXECUTION = re.compile(r"SLICE-[0-9]{3,}\Z")
MAX_RECORD = 4 * 1024 * 1024
PARTICIPANTS = frozenset({
    "queue", "pair", "source", "objective", "program", "epoch", "binding", "admission",
    "composition", "helpers", "handoff", "plan", "resume", "authoring",
})
STAGES = (
    ("admitted", frozenset({"queue", "source", "pair"})),
    ("canonical_published", frozenset({"source"})),
    ("aggregate_committed", frozenset({"objective"})),
    ("objective_accepted", frozenset({"program"})),
    ("impact_settled", frozenset({"epoch"})),
    ("epoch_advanced", frozenset({"binding"})),
    ("adopted_awaiting_replan", frozenset({"plan"})),
    ("replanned", frozenset({"resume"})),
    ("complete", frozenset()),
)
_CURRENT = ContextVar("material_adoption_capability", default=None)
_SEAL = object()
_PLANNING = ("artifacts", "phase", "readiness")


def require(condition, message):
    if not condition:
        raise WorkflowError("MATERIAL_ADOPTION_BLOCKED", message)


def _root(run):
    return run / "factory/material-adoption"


def _bounded(value):
    require(len(stable(value)) <= MAX_RECORD, "material adoption record exceeds bound")
    return value


def _immutable(path, value):
    _bounded(value)
    if path.exists():
        require(read(path) == value, "immutable adoption evidence changed")
    else:
        write(path, value, exclusive=True)


def selection(run):
    """Read under P; malformed/uncertain selections never mean no operation."""
    pointer = _root(run) / "pending.json"
    if not pointer.exists() and not pointer.is_symlink():
        return None
    selected = read(pointer)
    require(set(selected) == {"intent_sha256"} and SHA.fullmatch(str(selected["intent_sha256"])),
            "material adoption selector is invalid")
    directory = _root(run) / selected["intent_sha256"]
    intent = read(directory / "intent.json")
    state = read(directory / "state.json")
    require(set(state) == {"intent_sha256", "stage", "sequence", "status", "last_receipt"}
            and digest(intent) == selected["intent_sha256"] and intent.get("schema") == SCHEMA
            and intent.get("run_dir") == str(run)
            and state.get("intent_sha256") == selected["intent_sha256"]
            and state.get("stage") in dict(STAGES)
            and type(state.get("sequence")) is int
            and state["sequence"] == [s for s, _ in STAGES].index(state["stage"])
            and state.get("status") in {"ready", "running", "interrupted", "complete"},
            "material adoption state or identity is invalid")
    require((state["status"] == "complete") == (state["stage"] == "complete"),
            "material adoption completion is inconsistent")
    if state["sequence"]:
        prior = read(directory / f"stage-{state['sequence'] - 1:04d}.json")
        require(digest(prior) == state["last_receipt"]
                and prior.get("intent_sha256") == selected["intent_sha256"]
                and prior.get("sequence") == state["sequence"] - 1
                and prior.get("stage") == STAGES[state["sequence"] - 1][0],
                "material adoption stage history changed")
    else:
        require(state["last_receipt"] is None, "initial adoption has foreign history")
    return intent, state


def guard_participant(run, action):
    """Every canonical mutator must call this under its existing P ownership."""
    require(action in PARTICIPANTS, "unknown material adoption participant")
    selected = selection(run)
    if selected is None:
        return
    intent, state = selected
    require(not _Operation(run, intent, None).unresolved_children(),
            "canonical writer excluded by unresolved child custody")
    if state["status"] == "complete":
        require(state["stage"] == "complete", "completed adoption lost its final stage")
        return
    capability = _CURRENT.get()
    require(capability is not None and capability[0] is _SEAL
            and capability[1:] == (run, digest(intent), state["stage"], state["sequence"])
            and state["status"] == "running"
            and action in dict(STAGES)[state["stage"]],
            "canonical writer excluded by pending material adoption")


@contextmanager
def _locks(run, execution, identity):
    """O/E/P are all one-attempt; never wait while holding a different lock."""
    require(run == run.resolve() and EXECUTION.fullmatch(execution)
            and SHA.fullmatch(identity), "unsafe adoption lock identity")
    with ExitStack() as stack:
        stack.enter_context(try_lock(_root(run) / identity, "custody.lock"))
        stack.enter_context(try_lock(run / "execution" / execution))
        stack.enter_context(try_lock(run.parent))
        yield


def pristine_records(coordinator, waves, tasks, expected_waves, expected_tasks, forbidden):
    """Compare complete canonical prepared projections, never normalize history.

    ``expected_*`` must be derived by the adapter from the original locked plan,
    not accepted from caller JSON. Resource/history inventories come from all
    authoritative owners; a missing inventory is a rejection, not an empty set.
    """
    require(coordinator.get("status") == "prepared"
            and coordinator.get("active_wave") is None, "candidate is not pristine prepared work")
    inventory_keys = {
        "assignments", "selected_assignments", "results", "admissions", "native_launches",
        "sessions", "worker_paths", "worker_branches", "worker_registrations",
        "allocation_journals", "worker_slots", "diagnostic_slots", "evaluators",
        "runtime_leases", "recovery_history", "revision_history",
    }
    require(type(forbidden) is dict and set(forbidden) == inventory_keys
            and all(type(v) is list and not v for v in forbidden.values()),
            "worker history/resource inventory is missing or nonempty")
    require(type(waves) is dict and waves and waves == expected_waves
            and type(tasks) is dict and tasks and tasks == expected_tasks,
            "prepared records differ from their complete canonical projections")
    null_fields = {
        "assignment_digest", "result_digest", "commit", "worker_session_hash",
        "dispatched_at", "worker_started_at", "last_heartbeat_at", "dispatched_clock",
        "worker_started_clock", "last_heartbeat_clock", "heartbeat_phase", "finish_intent",
    }
    task_keys = null_fields | {"schema", "wave_id", "status", "task",
                              "task_definition_digest", "attempt", "heartbeat_sequence",
                              "worker_session_hash_history"}
    for task in tasks.values():
        require(set(task) == task_keys and task["status"] == "planned"
                and type(task["attempt"]) is int and task["attempt"] == 0
                and type(task["heartbeat_sequence"]) is int and task["heartbeat_sequence"] == 0
                and task["worker_session_hash_history"] == []
                and all(task[key] is None for key in null_fields),
                "planned task retains lifecycle history")
    for wave in waves.values():
        require(wave.get("status") == "planned" and wave.get("task_ids")
                and wave.get("ready_task_ids") == wave["task_ids"]
                and all(wave.get(k) == [] for k in
                        ("active_task_ids", "admitted_task_ids", "integrated_task_ids", "cleanup_retained"))
                and wave.get("base_head") is None and wave.get("integration_head") is None,
                "planned wave retains allocation history")
    return digest({"coordinator": coordinator, "waves": waves, "tasks": tasks,
                   "forbidden": forbidden})


class _ChildRecorder:
    """Attach this exact stage's intent to the existing process-group owner.

    The pre-spawn planned record deliberately survives failure before birth
    observation. It never authorizes adopting a later PID or repeating a child.
    """

    def __init__(self, operation, state):
        self.operation = operation
        self.state = {**state, "status": "running"}
        self.number = max((row["number"] for row in operation.children()
                           if row["sequence"] == state["sequence"]), default=0)

    def _check(self):
        op = self.operation
        require(selection(op.run) == (op.intent, self.state)
                and _CURRENT.get() == (_SEAL, op.run, op.identity,
                                       self.state["stage"], self.state["sequence"]),
                "material child lost its original stage authority")
        # This capability check is pure: it must never recursively launch Git.
        op.adapter.custody_check(op.run, op.intent, self.state)

    def workspace_run(self):
        self._check()
        return self.operation.run

    def _path(self, identity):
        require(SHA.fullmatch(str(identity)), "invalid material child identity")
        return self.operation.directory / "children" / (identity + ".json")

    def prepare_anchor(self):
        self._check()
        self.number += 1
        require(self.number <= 4096, "material child inventory exceeds bound")
        identity = digest({"sequence": self.state["sequence"], "number": self.number})
        _immutable(self._path(identity), {
            "intent_sha256": self.operation.identity, "stage": self.state["stage"],
            "sequence": self.state["sequence"], "number": self.number,
            "identity": None, "status": "planned", "commands": [],
        })
        return identity

    def started(self, identity, pid):
        self._check()
        path = self._path(identity)
        row = read(path)
        require(row["status"] == "planned" and row["identity"] is None,
                "material child already has birth evidence")
        observed = self.operation.adapter.process_identity(pid)
        require(observed.get("pid") == pid, "material child birth observation differs")
        write(path, {**row, "identity": observed, "status": "running"})

    def command(self, identity, argv, cwd):
        self._check()
        path, op = self._path(identity), self.operation
        row = read(path)
        require(row["status"] == "running" and row["identity"] is not None,
                "material command has no original process custody")
        require(type(argv) is list and argv and all(type(arg) is str and "\0" not in arg for arg in argv),
                "material command arguments are invalid")
        location = Path.cwd() if cwd is None else Path(cwd)
        require(location == location.resolve(), "material command directory is not canonical")
        accepted_exits = op.adapter.command_allowed(op.run, op.intent, self.state, argv, location)
        require(type(accepted_exits) is list and all(type(code) is int for code in accepted_exits)
                and accepted_exits in ([0], [0, 1]), "canonical child exit contract is invalid")
        index = len(row["commands"])
        require(index < 4096, "material command inventory exceeds bound")
        write(path, {**row, "commands": [*row["commands"], {
            "argv_sha256": digest(argv), "cwd": str(location), "accepted_exits": accepted_exits,
            "status": "running", "result": None,
        }]})
        return index

    def result(self, identity, index, result):
        path = self._path(identity)
        row = read(path)
        require(type(index) is int and 0 <= index < len(row["commands"])
                and row["commands"][index]["status"] == "running", "material child result changed")
        observation = {key: result[key] for key in ("exit_code", "stop_reason", "local_group_quiescent")}
        observation["streams"] = {
            name: {key: result[name][key] for key in ("bytes", "sha256", "complete")}
            for name in ("stdout", "stderr")
        }
        commands = list(row["commands"])
        commands[index] = {**commands[index], "status": "observed", "result": observation}
        write(path, {**row, "commands": commands})

    def closed(self, identity):
        path = self._path(identity)
        row = read(path)
        require(row["status"] in {"planned", "running", "quiescent"}, "invalid material child state")
        # Only the original OwnedProcessGroup.verify_absent invokes this hook.
        write(path, {**row, "status": "quiescent"})


class _Operation:
    """Internal, already authenticated integration context; not a public authority."""

    def __init__(self, run, intent, adapter):
        self.run, self.intent, self.adapter = run, intent, adapter
        self.identity = digest(intent)
        self.directory = _root(run) / self.identity

    def begin(self):
        require(self.intent.get("schema") == SCHEMA and self.intent.get("run_dir") == str(self.run),
                "adoption intent is foreign")
        prior = selection(self.run)
        require(prior is None or prior[1]["status"] == "complete"
                or prior[0] == self.intent, "another material adoption owns this project")
        if prior is not None and prior[0] == self.intent:
            require(prior[1]["status"] in {"ready", "complete"},
                    "prior effect custody must be reconciled before continuation")
            return
        _immutable(self.directory / "intent.json", self.intent)
        _immutable(self.directory / "state.json", {
            "intent_sha256": self.identity, "stage": "admitted", "sequence": 0,
            "status": "ready", "last_receipt": None,
        })
        write(_root(self.run) / "pending.json", {"intent_sha256": self.identity})

    def stage(self, expected_stage, callback, *, _planning=None):
        """One attempt only. A failure retains running/interrupted custody."""
        intent, before = selection(self.run)
        require(intent == self.intent and before["stage"] == expected_stage
                and before["status"] == "ready" and expected_stage != "complete",
                "adoption stage or authority changed")
        require(_planning is None or expected_stage == "adopted_awaiting_replan"
                and _planning in _PLANNING, "unknown fixed planning substep")
        if _planning is not None:
            position = _PLANNING.index(_planning)
            require(all((self.directory / f"planning-{name}.json").exists()
                        for name in _PLANNING[:position])
                    and not any((self.directory / f"planning-{name}.json").exists()
                                for name in _PLANNING[position:]), "planning substep is out of order")
        self.adapter.revalidate(self.run, self.intent, before)
        running = {**before, "status": "running"}
        write(self.directory / "state.json", running)
        from workflow_process import _author_custody
        require(_author_custody.get() is None, "material stage cannot borrow another child's custody")
        token = _CURRENT.set((_SEAL, self.run, self.identity, before["stage"], before["sequence"]))
        custody = _ChildRecorder(self, before)
        custody_token = _author_custody.set(custody)
        try:
            result = callback(self)
            self.adapter.revalidate(self.run, self.intent, running)
            require(selection(self.run) == (self.intent, running), "adoption stage CAS lost authority")
            require(not self.unresolved_children(), "owned child custody remains uncertain")
            require(all(command["result"]["exit_code"] in command["accepted_exits"]
                        and command["result"]["stop_reason"] == "exited"
                        and all(stream["complete"] for stream in command["result"]["streams"].values())
                        for row in self.children() if row["sequence"] == before["sequence"]
                        for command in row["commands"]),
                    "failed child cannot be hidden by its stage callback")
            # A canonical managed operation retains its same pinned anchor
            # between commands. Earlier raw False observations remain intact;
            # unresolved_children above requires its actual final verify_absent.
            receipt = _bounded({"intent_sha256": self.identity, "stage": expected_stage,
                                "sequence": before["sequence"], "result": result})
            if _planning is not None:
                _immutable(self.directory / f"planning-{_planning}.json", {**receipt, "substep": _planning})
                write(self.directory / "state.json", before)
                return result
            _immutable(self.directory / f"stage-{before['sequence']:04d}.json", receipt)
            next_stage = STAGES[[s for s, _ in STAGES].index(expected_stage) + 1][0]
            write(self.directory / "state.json", {
                "intent_sha256": self.identity, "stage": next_stage,
                "sequence": before["sequence"] + 1,
                "status": "complete" if next_stage == "complete" else "ready",
                "last_receipt": digest(receipt),
            })
            return result
        except BaseException:
            # No automatic cleanup/replay guesses. Even callback errors with no
            # child can have applied a canonical write and need owner diagnosis.
            if selection(self.run) == (self.intent, running):
                write(self.directory / "state.json", {**running, "status": "interrupted"})
            raise
        finally:
            _author_custody.reset(custody_token)
            _CURRENT.reset(token)

    def unresolved_children(self):
        return [digest(row) for row in self.children()
                if row["status"] != "quiescent" or row["identity"] is None
                or any(command["status"] != "observed" for command in row["commands"])]

    def children(self):
        directory = self.directory / "children"
        if not directory.exists() and not directory.is_symlink():
            return []
        require(directory.is_dir() and not directory.is_symlink(), "unsafe child inventory directory")
        paths = sorted(directory.iterdir())
        require(len(paths) <= 4096, "owned child inventory exceeds bound")
        result = []
        for path in paths:
            row = read(path)
            require(set(row) == {"intent_sha256", "stage", "sequence", "number", "identity", "status", "commands"}
                    and row.get("intent_sha256") == self.identity
                    and row.get("stage") in dict(STAGES)
                    and type(row.get("sequence")) is int
                    and row["sequence"] == [s for s, _ in STAGES].index(row["stage"])
                    and type(row["number"]) is int and 0 < row["number"] <= 4096
                    and row.get("status") in {"planned", "running", "quiescent"}
                    and path.name == digest({"sequence": row["sequence"], "number": row["number"]}) + ".json",
                    "owned child custody record is invalid")
            identity = row["identity"]
            require(identity is None or (type(identity) is dict
                    and set(identity) == {"pid", "boot_id", "start_identity"}
                    and type(identity["pid"]) is int and identity["pid"] > 0
                    and all(type(identity[key]) is str and identity[key]
                            for key in ("boot_id", "start_identity"))), "child birth identity is invalid")
            require(type(row["commands"]) is list and len(row["commands"]) <= 4096,
                    "child command inventory is invalid")
            for command in row["commands"]:
                require(set(command) == {"argv_sha256", "cwd", "accepted_exits", "status", "result"}
                        and SHA.fullmatch(str(command["argv_sha256"]))
                        and type(command["cwd"]) is str and Path(command["cwd"]).is_absolute()
                        and type(command["accepted_exits"]) is list
                        and all(type(code) is int for code in command["accepted_exits"])
                        and command["accepted_exits"] in ([0], [0, 1])
                        and command["status"] in {"running", "observed"}
                        and (command["result"] is None if command["status"] == "running" else
                             type(command["result"]) is dict
                             and set(command["result"]) == {"exit_code", "stop_reason", "local_group_quiescent", "streams"}),
                        "child command result is invalid")
                if command["status"] == "observed":
                    observed = command["result"]
                    require((observed["exit_code"] is None or type(observed["exit_code"]) is int)
                            and type(observed["stop_reason"]) is str and observed["stop_reason"]
                            and type(observed["local_group_quiescent"]) is bool
                            and type(observed["streams"]) is dict
                            and set(observed["streams"]) == {"stdout", "stderr"}, "child termination result is invalid")
                    for stream in observed["streams"].values():
                        require(type(stream) is dict and set(stream) == {"bytes", "sha256", "complete"}
                                and type(stream["bytes"]) is int and stream["bytes"] >= 0
                                and SHA.fullmatch(str(stream["sha256"]))
                                and type(stream["complete"]) is bool, "child output proof is invalid")
            result.append(row)
        for sequence in {row["sequence"] for row in result}:
            numbers = sorted(row["number"] for row in result if row["sequence"] == sequence)
            require(numbers == list(range(1, len(numbers) + 1)), "child inventory has a gap or duplicate")
        return result

    def child(self, argv, *, cwd, env, control=None):
        """Retain exact group custody before allowing a child command to launch.

        The adapter authenticates the process-start identity and every current
        effect boundary. No environment or command content is persisted here.
        """
        from workflow_process import Capture, _author_custody, run_owned
        selected = selection(self.run)
        require(selected is not None and selected[0] == self.intent
                and selected[1]["status"] == "running"
                and _CURRENT.get() == (_SEAL, self.run, self.identity,
                                       selected[1]["stage"], selected[1]["sequence"]),
                "child launch has no active material stage")
        require(isinstance(_author_custody.get(), _ChildRecorder)
                and _author_custody.get().operation is self, "child has no original material recorder")
        result = run_owned(argv, cwd=cwd, env=env, control=control,
                           policy={"observation_interval_seconds": 30, "deadline": None},
                           stdout_capture=Capture(MAX_RECORD), stderr_capture=Capture(MAX_RECORD))
        require(result is not None and result["exit_code"] == 0 and result["stop_reason"] == "exited"
                and all(result[k]["complete"] and result[k]["data"] is not None for k in ("stdout", "stderr")),
                "owned adoption command failed or its output is incomplete")
        return result["stdout"]["data"]


@contextmanager
def open_adoption(run, execution, proposal, *, session):
    """Authenticate pure custody first, then full owner proof under O/E/P."""
    import workflow_material_adoption_integration as integration
    adapter = integration.authorize(run, execution, proposal, session=session)
    require(adapter.participants == PARTICIPANTS, "material adoption participant closure is incomplete")
    identity = digest({"run": str(run), "execution": execution, "proposal": proposal})
    with _locks(run, execution, identity):
        with integration._inspection(run, execution, session):
            intent = adapter.freeze(run, execution, proposal)
            selected = selection(run)
            adapter.revalidate(run, intent, None if selected is None or selected[0] != intent else selected[1])
        operation = _Operation(run, intent, adapter)
        operation.begin()
        yield operation
