"""Read-only eligibility for in-claim candidate test repairs before fresh claim."""

import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import stat

import workflow_execution as engine
from workflow_state import WorkflowError, digest, read

SCHEMA = "workflow/candidate-test-context-v1"
MAXIMUM_FILE = 1048576


def require(condition, message):
    if not condition:
        raise WorkflowError("CANDIDATE_TEST_INVALID", message)


def _source(path):
    """Capture bounded reviewed text and mode from one stable descriptor."""
    from workflow_security import contains_sensitive
    engine._reject_symlink_components(path, "candidate test")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(descriptor)
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                    and before.st_size <= MAXIMUM_FILE, "candidate test must be bounded single-link regular text")
            content = bytearray()
            while chunk := os.read(descriptor, min(65536, MAXIMUM_FILE - len(content) + 1)):
                content.extend(chunk)
                require(len(content) <= MAXIMUM_FILE, "candidate test exceeds byte bound")

            def identity(value):
                return (value.st_dev, value.st_ino, value.st_mode, value.st_nlink,
                        value.st_size, value.st_mtime_ns, value.st_ctime_ns)

            require(identity(before) == identity(os.fstat(descriptor)) == identity(path.lstat()),
                    "candidate test changed during observation")
        finally:
            os.close(descriptor)
        source = content.decode("utf-8")
        require("\0" not in source and not contains_sensitive(source), "candidate test must be reviewed safe text")
        return {"mode": "100755" if before.st_mode & 0o111 else "100644",
                "sha256": hashlib.sha256(content).hexdigest()}
    except (OSError, UnicodeError) as error:
        raise WorkflowError("CANDIDATE_TEST_INVALID", "candidate test source is unavailable or invalid") from error


def _baseline(worker, base, name):
    from workflow_revision import _raw_git
    row = _raw_git(worker, "ls-tree", "-z", base, "--", ":(literal)" + name)
    if not row:
        return None
    match = re.fullmatch(rb"(100644|100755) blob ([0-9a-f]{40,64})\t" + re.escape(name.encode()) + rb"\0", row)
    require(match is not None, "baseline test must be regular source")
    blob = match[2].decode()
    size = _raw_git(worker, "cat-file", "-s", blob).strip()
    require(size.isdigit() and int(size) <= MAXIMUM_FILE, "baseline test exceeds byte bound")
    content = _raw_git(worker, "cat-file", "blob", blob)
    require(len(content) == int(size), "baseline test blob changed")
    return {"mode": match[1].decode(), "sha256": hashlib.sha256(content).hexdigest()}


def _test_path(name, scope):
    require(isinstance(name, str) and 0 < len(name.encode("utf-8")) <= 1024,
            "candidate test path must be bounded text")
    path = PurePosixPath(name)
    require(not path.is_absolute() and path.as_posix() == name and path.is_relative_to(scope)
            and ".." not in path.parts and "\\" not in name
            and all(ord(c) >= 32 and ord(c) != 127 for c in name)
            and not any(part.startswith(".") for part in path.parts),
            "candidate test path must be canonical and within scope")
    local = path.relative_to(scope)
    python = ("tests" in local.parts[:-1] or "test" in local.parts[:-1]) and (
        re.fullmatch(r"test_[A-Za-z0-9_-]+\.py|[A-Za-z0-9_-]+_test\.py", local.name) is not None)
    web = re.fullmatch(r"[A-Za-z0-9_-]+\.(?:test|spec)\.[cm]?[jt]sx?", local.name) is not None
    require((python or web) and not any(p in {"fixtures", "__fixtures__", "contracts"} for p in local.parts),
            "candidate repair requires test source, not configuration or shared fixtures")
    return path


def _protected(run, assignment):
    from workflow_inputs import frozen, implicit_inputs
    basis = read(run / "bases" / assignment["execution_id"] / (assignment["basis_sha256"] + ".json"))
    require(engine.canonical_digest(basis) == assignment["basis_sha256"], "candidate test basis changed")
    scope = PurePosixPath(assignment["project_scope"])
    protected = set(implicit_inputs(str(scope)))
    policy = basis.get("task_acceptance_policy")
    require(policy is not None and engine.canonical_digest(policy) == basis.get("task_acceptance_policy_sha256"),
            "candidate test repair requires exact frozen acceptance")
    for task in policy["tasks"].values():
        for criterion in task["criteria"]:
            check = criterion.get("check") or {}
            protected.update((scope / name).as_posix() for name in check.get("harness", {}))
    inputs = frozen(run, basis["input_dependencies_sha256"])["claims"] if basis.get("input_dependencies_sha256") else []
    return protected, inputs


def _context(run, execution, assignment, receipt_sha256, files, admitted):
    from workflow_inputs import matches
    from workflow_support_revision import observe_stopped_failure_context, _candidate
    run = run.absolute()
    require(isinstance(files, list) and 1 <= len(files) <= 32
            and all(isinstance(name, str) for name in files) and len(set(files)) == len(files),
            "candidate repair requires one to 32 unique test paths")
    _, _, stopped = observe_stopped_failure_context(run, execution, assignment, receipt_sha256)
    require(stopped["helper_review"] is None and stopped["observed_basis_sha256"] == assignment["basis_sha256"],
            "candidate test repair requires current helpers")
    worker = Path(assignment["worktree"])
    scope = PurePosixPath(assignment["project_scope"])
    protected, inputs = _protected(run, assignment)
    claims = tuple(engine.WriteClaim(**item) for item in assignment["write_claims"])
    changed = set(engine._working_paths(worker))
    rows = {}
    for name in sorted(files):
        relative = _test_path(name, scope)
        require(name not in protected and not any(matches(name, claim) for claim in inputs),
                "candidate test is a frozen acceptance or declared input")
        require(engine._path_allowed(name, claims) and name in changed,
                "candidate test must be changed inside assignment claims")
        before = _baseline(worker, assignment["base_head"], name)
        after = _source(worker / relative)
        require(before is None or before["mode"] == after["mode"], "candidate test cannot change executable mode")
        require(before != after, "candidate test must differ from admitted base")
        rows[name] = {"before": before, "after": after}
    coordinator = engine._load_coordinator(run, execution)
    require(digest(_candidate(coordinator, assignment)) == stopped["candidate_sha256"]
            and digest(read(engine.task_path(run, execution, assignment["wave_id"], assignment["task_id"])))
            == stopped["state_sha256"], "stopped candidate changed during test observation")
    proof = {"schema": SCHEMA, "stopped_context": stopped, "base_head": assignment["base_head"], "files": rows}
    require(admitted is None or proof == admitted, "frozen candidate test proof changed")
    return proof


def candidate_test_context(run, execution, assignment, receipt_sha256, session, files, *, admitted=None):
    """Coordinator diagnostic entry; caller holds locks and owns publication."""
    from workflow_objectives import authorize_coordinator
    authorize_coordinator(run, session, owner="agentic-sdlc")
    return _context(run, execution, assignment, receipt_sha256, files, admitted)


def revalidate_candidate_test_context(run, execution, assignment, receipt_sha256, admitted):
    """Pure pre-claim check beneath independently authorized recovery owners."""
    require(isinstance(admitted, dict) and set(admitted) == {"schema", "stopped_context", "base_head", "files"}
            and admitted.get("schema") == SCHEMA and isinstance(admitted.get("files"), dict),
            "candidate test recovery proof is invalid")
    return _context(run, execution, assignment, receipt_sha256, list(admitted["files"]), admitted)


def require_candidate_test_recovery(run, execution, assignment, binding):
    """Verify eligibility before authorization/claim, never during active edits."""
    authority = binding.get("repair_authority") or {}
    if authority.get("corrective_mode") != "candidate_test_repair":
        require("candidate_test" not in authority, "unrelated recovery cannot carry candidate test authority")
        return
    require(authority.get("classification") == "TEST_DEFECT", "candidate test repair requires TEST authority")
    revalidate_candidate_test_context(run, execution, assignment, binding["worker_result_receipt_sha256"],
                                     authority.get("candidate_test"))
