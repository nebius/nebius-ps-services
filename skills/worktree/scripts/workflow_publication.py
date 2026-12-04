"""Registered canonical-spec ownership at the paired publication boundary.

The Git-common registry is an explicit lease, never a run-discovery heuristic.
It contains identities only; normalized intent remains in private run state.
"""
from contextlib import contextmanager
import hashlib
import os
import re
import stat
from pathlib import Path

from workflow_state import WorkflowError, lock, read, write
from workflow_objectives import validate_run, session_hash
from workflow_spec_checkout import _git, resolve_spec_checkout

SCHEMA = "workflow/spec-publication-owner-v1"


def _require_migration(ok, message):
    if not ok:
        raise WorkflowError("OWNERSHIP_INVALID", message)


def _proof_bytes(path):
    from local_workflow import legacy
    value = read(path)  # Existing private-file and ancestor ownership checks.
    data = legacy._read(path, limit=4 * 1024 * 1024)[0]
    _require_migration(legacy._object(data) == value, "publication proof changed during observation")
    return data


def _replacement_snapshot(project):
    """Read an existing replacement registration; never instantiate its owner."""
    from local_workflow import legacy
    root = legacy._path(os.environ.get(
        "LOCAL_WORKFLOW_STATE_HOME", str(Path.home() / ".local/state/agent-workflows"),
    ))
    key = hashlib.sha256(os.fsencode(str(project))).hexdigest()
    pointer = root / "projects" / key / "current.json"
    if not pointer.exists() and not pointer.is_symlink():
        return None
    pointer_bytes = _proof_bytes(pointer)
    identity = legacy._object(pointer_bytes).get("objective_id")
    _require_migration(isinstance(identity, str) and re.fullmatch(r"[a-f0-9]{64}", identity),
                       "replacement project identity is invalid")
    directory = pointer.parent / "objectives" / identity
    config_bytes = _proof_bytes(directory / "project.json")
    config = legacy._object(config_bytes)
    database = directory / "project.sqlite"
    _require_migration(config.get("schema") == "local-workflow/project-v1"
                       and config.get("project_root") == str(project)
                       and config.get("project_id") == identity
                       and config.get("database") == str(database),
                       "replacement project registration differs")
    legacy._path(database)
    for path in (directory, database, Path(str(database) + "-wal"), Path(str(database) + "-shm")):
        try:
            info = path.lstat()
        except FileNotFoundError:
            _require_migration(path not in (directory, database), "replacement database is missing")
            continue
        _require_migration(info.st_uid == os.getuid() and not info.st_mode & 0o077
                           and (stat.S_ISDIR(info.st_mode) if path == directory
                                else stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
                           "replacement database is unsafe")
    # Absence is handled above. An existing registration requires the real driver.
    import sqlite3
    connection = None
    try:
        connection = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.05)
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.set_progress_handler(lambda: 1, 20000)
        connection.execute("BEGIN")
        _require_migration(connection.execute("PRAGMA application_id").fetchone()[0] == 0x4C575042
                           and connection.execute("PRAGMA user_version").fetchone()[0] == 1,
                           "replacement database schema differs")
        row = connection.execute("SELECT config_json,state FROM project WHERE singleton=1").fetchone()
        _require_migration(row is not None and len(row[0]) <= 131072
                           and legacy._object(row[0].encode()) == config
                           and row[1] in {"paused", "completed"},
                           "replacement project is not paused or completed")
        items = connection.execute("SELECT id,state,run_dir FROM items ORDER BY id LIMIT 4097").fetchall()
        _require_migration(len(items) <= 4096 and all(
            item[1] in {"pending", "ready", "delivered", "blocked", "cancelled"} for item in items
        ), "replacement project still has active or uncertain work")
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='amendments'").fetchone():
            _require_migration(connection.execute(
                "SELECT 1 FROM amendments WHERE state IS NULL OR state NOT IN ('complete','aborted') LIMIT 1",
            ).fetchone() is None, "replacement project has an unfinished amendment")
        return pointer_bytes, config_bytes, row, items
    except sqlite3.Error as error:
        raise WorkflowError("OWNERSHIP_INVALID", "replacement project could not be read safely") from error
    finally:
        if connection is not None:
            connection.close()


def _migration_snapshot(project, path, owner, objective_sha256, basis_sha256):
    """Authenticate the retired lease without replaying the old proof graph."""
    from agent_runtime import agent_home, native_session_id
    from local_workflow import legacy
    run_dir = Path(owner["run_dir"])
    run_bytes = _proof_bytes(run_dir / "run.json")
    run = legacy._object(run_bytes)
    if not (run.get("status") == "migrated" or run.get("fence") == "migrated" or "migration" in run):
        return None
    _require_migration(project == project.resolve() and str(project) in (
        run.get("project_root"), run.get("logical_project_root"),
    ) and run.get("project_root") == owner["selected_project"]
                       and run.get("git_common_dir") == str(path.parent.parent),
                       "migrated publication belongs to another project")
    _require_migration(objective_sha256 is None and basis_sha256 is None,
                       "retired workflow authority cannot authorize ordinary publication")
    native = native_session_id()
    _require_migration(isinstance(native, str) and bool(native), "native publication identity is missing")
    discovery = legacy.detect(project, agent_home())
    matches = [row for row in discovery["migrated"] if row["run_dir"] == str(run_dir)]
    _require_migration(discovery["status"] == "clear" and len(matches) == 1
                       and matches[0]["owner"] == owner["owner"]
                       and matches[0]["run_sha256"] == hashlib.sha256(run_bytes).hexdigest(),
                       "registered migration is incomplete or no longer current")
    migration = run["migration"]
    receipt_path = legacy._path(migration.get("receipt"))
    receipt_bytes = _proof_bytes(receipt_path)
    receipt = legacy._object(receipt_bytes)
    _require_migration(receipt_path.name == "complete.json"
                       and receipt.get("schema") == "local-workflow/migration-complete-v1"
                       and receipt.get("status") == "migrated"
                       and receipt.get("old_run") == str(run_dir)
                       and receipt.get("prepared_sha256") == migration.get("prepared_sha256")
                       and receipt.get("run_sha256") == hashlib.sha256(run_bytes).hexdigest()
                       and re.fullmatch(r"[a-f0-9]{64}", str(migration.get("prepared_sha256")))
                       and all(receipt.get(key) is False for key in (
                           "acceptance_credit", "budget_reset", "legacy_claims_released",
                       )), "migration completion does not preserve the old obligations")
    journal = _proof_bytes(receipt_path.parent / "cutover.json")
    _require_migration(hashlib.sha256(journal).hexdigest() == receipt.get("journal_sha256"),
                       "migration quiescence journal differs")
    proofs = {str(p): _proof_bytes(p) for p in (
        path, run_dir.parent / "project.json", run_dir.parent / "active-run.json",
    )}
    tasks = []
    for task_path in (run_dir / "execution").glob("*/tasks/*/*.json"):
        _require_migration(len(tasks) < 4096, "retained worker inventory exceeds its bound")
        data = _proof_bytes(task_path)
        task = legacy._object(data)
        _require_migration(session_hash(native) != task.get("worker_session_hash")
                           and session_hash(native) not in task.get("worker_session_hash_history", []),
                           "legacy workers report gaps; they cannot publish canonical specifications")
        tasks.append((str(task_path), hashlib.sha256(data).hexdigest()))
    replacement_root = legacy._path(run.get("logical_project_root", run["project_root"]))
    return native, run_bytes, receipt_bytes, journal, proofs, sorted(tasks), _replacement_snapshot(replacement_root)


def registry_path(project: Path) -> Path:
    repo = Path(_git(project, "rev-parse", "--show-toplevel"))
    common = Path(_git(project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    scope = project.relative_to(repo).as_posix()
    key = hashlib.sha256(scope.encode()).hexdigest()
    return common / "workflow-spec-publication" / (key + ".json")


def register(run_dir: Path, feature: str, selected: Path) -> None:
    run, _objective = validate_run(run_dir)
    path = registry_path(selected)
    value = {"schema": SCHEMA, "run_dir": str(run_dir), "execution_id": feature,
             "selected_project": str(selected), "owner": run["owner"]}
    with lock(path.parent):
        disposition = path.with_name(path.stem + ".retired.json")
        if disposition.exists() or disposition.is_symlink():
            raise WorkflowError("SPEC_CONFLICT", "retired publication binding cannot be reactivated")
        if path.exists():
            prior = read(path)
            if prior == value:
                return
            if prior.get("schema") != SCHEMA:
                raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "unsupported specification owner registry")
            if (prior.get("run_dir") == str(run_dir) and prior.get("selected_project") == str(selected)
                    and (run_dir / "phase/index.json").exists()):
                from workflow_phase import current
                current(run_dir, feature)
                # The registry is a run lease. Its original execution remains
                # provenance, never an implicit selector for a sibling phase.
                return
            old_run, _ = validate_run(Path(prior["run_dir"]))
            old = read(Path(prior["run_dir"]) / "execution" / prior["execution_id"] / "coordinator.json")
            if old.get("status") == "deferred":
                from workflow_continuation import verify_deferred
                verify_deferred(Path(prior["run_dir"]), prior["execution_id"])
            elif old.get("status") != "done" and old_run.get("status") != "cancelled":
                raise WorkflowError("SPEC_CONFLICT", "another run owns canonical publication")
        write(path, value)


def retire_migrated_binding(project: Path, *, expected_binding_sha256: str,
                            expected_migration_receipt_sha256: str) -> dict:
    """Explicit one-off lease retirement; preserve the original registry and run."""
    import sys
    scripts = str(Path(__file__).resolve().parents[2] / "maintain-project-specs/scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from project_specs_lib import ownership
    from project_specs_lib.transaction import spec_pair_lock
    from project_specs_lib.contracts import ProjectSpecError
    project = Path(project)
    _require_migration(project.is_absolute() and project == project.resolve(),
                       "retirement requires the exact canonical project")
    _require_migration(all(re.fullmatch(r"[0-9a-f]{64}", str(value)) for value in (
        expected_binding_sha256, expected_migration_receipt_sha256,
    )), "retirement requires exact original proof digests")
    path, disposition = ownership.paths(project)
    original = _proof_bytes(path)
    _require_migration(hashlib.sha256(original).hexdigest() == expected_binding_sha256,
                       "publication binding changed before retirement")
    owner = read(path)
    _require_migration(owner.get("schema") == SCHEMA, "publication owner schema differs")
    run_dir = Path(owner["run_dir"])
    _require_migration(run_dir.is_absolute() and run_dir == run_dir.resolve(),
                       "retirement run path is invalid")
    try:
        with lock(run_dir.parent), lock(path.parent), spec_pair_lock(
            project, Path(_git(project, "rev-parse", "--show-toplevel")),
        ):
            _require_migration(_proof_bytes(path) == original, "publication binding changed during retirement")
            if disposition.exists() or disposition.is_symlink():
                ownership.snapshot(project)
                completed = read(disposition)
                _require_migration(completed.get("migration_receipt_sha256") == expected_migration_receipt_sha256,
                                   "retirement replay names another migration")
            else:
                proof = _migration_snapshot(project, path, owner, None, None)
                _require_migration(proof is not None, "only a proven migrated binding can retire")
                _require_migration(hashlib.sha256(proof[2]).hexdigest() == expected_migration_receipt_sha256,
                                   "migration receipt changed before retirement")
                workers = set()
                for task_name, fingerprint in proof[5]:
                    data = _proof_bytes(Path(task_name))
                    _require_migration(hashlib.sha256(data).hexdigest() == fingerprint,
                                       "worker exclusions changed during retirement")
                    from local_workflow import legacy
                    task = legacy._object(data)
                    history = task.get("worker_session_hash_history", [])
                    _require_migration(type(history) is list and len(history) <= 4096,
                                       "worker history is invalid or oversized")
                    workers.update(history)
                    if task.get("worker_session_hash") is not None:
                        workers.add(task["worker_session_hash"])
                    _require_migration(len(workers) <= 4096, "worker exclusion inventory exceeds its bound")
                _require_migration(len(workers) <= 4096 and all(
                    isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for value in workers
                ), "worker exclusion inventory is invalid")
                completed = {
                    "schema": ownership.RETIREMENT_SCHEMA, "status": "retired",
                    "project_root": str(project), "git_common_dir": str(path.parent.parent),
                    "binding_sha256": expected_binding_sha256, "binding": owner,
                    "migration_receipt_sha256": expected_migration_receipt_sha256,
                    "migration_journal_sha256": hashlib.sha256(proof[3]).hexdigest(),
                    "excluded_worker_sessions": sorted(workers),
                }
                _require_migration(_migration_snapshot(project, path, owner, None, None) == proof,
                                   "migration proof changed during retirement")
                write(disposition, completed, exclusive=True)
            ownership.snapshot(project)
            return {"status": "retired", "receipt": str(disposition),
                    "sha256": hashlib.sha256(_proof_bytes(disposition)).hexdigest(),
                    "binding_sha256": expected_binding_sha256}
    except ProjectSpecError as error:
        raise WorkflowError(error.code, str(error)) from error


def _basis(run_dir: Path, feature: str):
    from workflow_impact import _basis_path
    from project_specs_lib.contracts import canonical_digest
    pointer = _basis_path(run_dir, feature)
    if not pointer.exists():
        return None
    record = read(pointer)
    fingerprint = record.get("sha256")
    if (record.get("schema") != "workflow/execution-basis-pointer-v2"
            or record.get("path") != f"bases/{feature}/{fingerprint}.json"
            or not isinstance(fingerprint, str) or len(fingerprint) != 64
            or any(c not in "0123456789abcdef" for c in fingerprint)
            or canonical_digest(read(run_dir / record["path"])) != fingerprint):
        raise WorkflowError("BASIS_INVALID", "publication basis identity is invalid")
    return fingerprint


@contextmanager
def publication_guard(project: Path, *, objective_sha256, basis_sha256):
    path = registry_path(project)
    disposition = path.with_name(path.stem + ".retired.json")
    if disposition.exists() or disposition.is_symlink():
        raise WorkflowError("SPEC_CONFLICT", "retired binding uses the ordinary paired publication owner")
    if not path.exists() and not path.is_symlink():
        yield lambda: None
        return
    owner = read(path)
    if owner.get("schema") != SCHEMA:
        raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "unsupported specification owner registry")
    run_dir = Path(owner["run_dir"])
    selected = Path(owner["selected_project"])
    if registry_path(selected) != path:
        raise WorkflowError("OWNERSHIP_INVALID", "specification owner belongs to another project")
    feature = owner["execution_id"]
    if (run_dir != run_dir.resolve() or selected != selected.resolve()
            or re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", str(feature)) is None):
        raise WorkflowError("OWNERSHIP_INVALID", "publication registry identity is invalid")
    with lock(run_dir.parent):
        def migration_snapshot():
            try:
                return _migration_snapshot(project, path, owner, objective_sha256, basis_sha256)
            except (ImportError, OSError, ValueError, TypeError, KeyError) as error:
                raise WorkflowError("OWNERSHIP_INVALID", "migration publication proof is unavailable or invalid") from error

        migrated = migration_snapshot()
        def check():
            if read(path) != owner:
                raise WorkflowError("SPEC_CONFLICT", "specification owner changed during publication")
            current_migration = migration_snapshot()
            if current_migration != migrated:
                raise WorkflowError("SPEC_CONFLICT", "migration publication proof changed during publication")
            if migrated is not None:
                # Completed migration retires this legacy lease. Ordinary paired
                # publication retains its Git/document CAS and task-scope rules;
                # a fresh CLI identity is not proof of a host-native root role.
                return
            from workflow_hq import require_execution_ready
            require_execution_ready(run_dir)
            from workflow_author_operations import guard_mutation
            guard_mutation(run_dir, "pair")
            if read(path) != owner:
                raise WorkflowError("SPEC_CONFLICT", "specification owner changed during publication")
            run, objective = validate_run(run_dir, owner=owner["owner"])
            from workflow_factory import active, publication_ready
            if active(run_dir):
                from agent_runtime import native_session_id
                native = native_session_id()
                if (native is None or session_hash(native) != run.get("coordinator_session_sha256")
                        or project != selected or objective_sha256 != objective["revisions"][-1]["sha256"]
                        or basis_sha256 is not None):
                    raise WorkflowError("OWNERSHIP_INVALID", "shared epoch publication requires the coordinator and aggregate checkout")
                publication_ready(run_dir)
                return
            if (run_dir / "phase/index.json").exists():
                from workflow_objectives import _writers_quiescent
                _writers_quiescent(run_dir)
                active_candidates = [read(p) for p in (run_dir / "execution").glob("*/coordinator.json")
                                     if read(p).get("status") not in {"done", "deferred"}]
                if len(active_candidates) > 1:
                    raise WorkflowError("SPEC_CONFLICT", "concurrent candidates require queued shared-epoch publication")
            coordinator = read(run_dir / "execution" / feature / "coordinator.json")
            if (run.get("project_root") != str(selected)
                    or run.get("git_common_dir") != str(path.parent.parent)
                    or coordinator.get("schema") != "workflow/execution-coordinator-v3"
                    or coordinator.get("run_id") != run_dir.name
                    or coordinator.get("execution_id") != feature
                    or coordinator.get("selected_project_root") != str(selected)):
                raise WorkflowError("OWNERSHIP_INVALID", "publication registry and execution identity disagree")
            from agent_runtime import native_session_id
            native = native_session_id()
            if native is not None:
                native_digest = session_hash(native)
                for task_path in sorted((run_dir / "execution").glob("*/tasks/*/*.json")):
                    task = read(task_path)
                    if (native_digest == task.get("worker_session_hash")
                            or native_digest in task.get("worker_session_hash_history", [])):
                        raise WorkflowError("OWNERSHIP_INVALID", "workers report gaps; canonical publication belongs to the root")
            if coordinator.get("status") == "done":
                delivered = (Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
                             if coordinator.get("delivery_mode") == "feature" else selected)
                if project != delivered:
                    raise WorkflowError("SPEC_CONFLICT", "canonical specifications belong to the delivered checkout")
                return
            if run.get("status") == "cancelled":
                if project != selected:
                    raise WorkflowError("SPEC_CONFLICT", "cancelled run does not own canonical publication")
                return
            if native is None or session_hash(native) != run.get("coordinator_session_sha256"):
                raise WorkflowError("OWNERSHIP_INVALID", "only the bound coordinator publishes canonical specs; workers report gaps")
            if coordinator.get("status") == "deferred":
                from workflow_continuation import verify_deferred
                verify_deferred(run_dir, feature)
                if objective_sha256 != objective["revisions"][-1]["sha256"] or basis_sha256 != _basis(run_dir, feature):
                    raise WorkflowError("SPEC_CONFLICT", "deferred publication requires current objective and frozen basis")
                from workflow_objectives import _writers_quiescent
                _writers_quiescent(run_dir)
                if project != selected:
                    raise WorkflowError("SPEC_CONFLICT", "deferred candidate is frozen; author independent work in the selected project")
                return
            if objective_sha256 != objective["revisions"][-1]["sha256"]:
                raise WorkflowError("SPEC_CONFLICT", "publication requires the current accepted objective digest")
            if basis_sha256 != _basis(run_dir, feature):
                raise WorkflowError("SPEC_CONFLICT", "publication execution basis is stale")
            if coordinator.get("bootstrap_objective_sha256") is not None and (
                coordinator.get("plan_digest") is None or coordinator.get("status") == "specs_sealing"
            ) and (
                coordinator.get("status") != "specs_prepared"
                or coordinator["bootstrap_objective_sha256"] != objective["revisions"][-1]["sha256"]
            ):
                raise WorkflowError("SPEC_CONFLICT", "specification bootstrap is not ready for publication")
            if project != resolve_spec_checkout(run_dir, selected, execution_id=feature):
                raise WorkflowError("SPEC_CONFLICT", "canonical specs belong to the registered integration checkout")
            from workflow_objectives import _writers_quiescent
            _writers_quiescent(run_dir)
        check()
        yield check
