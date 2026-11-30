"""One root-owned program, immutable slice definitions, and explicit phase barriers."""

from __future__ import annotations

from pathlib import Path
import re
import sys

from workflow_state import git_environment, WorkflowError, digest, read, write
from workflow_objectives import validate_run

SPEC_SCRIPTS = Path(__file__).resolve().parents[2] / "maintain-project-specs" / "scripts"
if str(SPEC_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SPEC_SCRIPTS))
from project_specs_lib.source_bundle import validate_bundle  # noqa: E402
from project_specs_lib.roadmap import check_schedule  # noqa: E402

SCHEMA = "workflow/program-v2"
SLICE = re.compile(r"SLICE-[0-9]{3,}\Z")
PHASE = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,79}\Z")
FEATURE = re.compile(r"FEAT-[0-9]{3,}\Z")
REQUIREMENT = re.compile(r"REQ-[0-9]{3,}\Z")


def reject(message):
    raise WorkflowError("PROGRAM_INVALID", message)


def _ids(value, pattern, *, empty=False):
    if (not isinstance(value, list) or not empty and not value
            or any(not isinstance(v, str) or pattern.fullmatch(v) is None for v in value)
            or len(value) != len(set(value))):
        reject("program identifiers must be unique bounded lists")
    return set(value)


def validate_definition(value, coverage, planning):
    if (not isinstance(value, dict) or set(value) != {"schema", "phases", "slices", "uat_criteria"}
            or value["schema"] != SCHEMA or not isinstance(value["phases"], list)
            or not value["phases"] or not isinstance(value["slices"], list) or not value["slices"]):
        reject("program must contain explicit phases and delivery slices")
    if planning is None:
        reject("program admission requires a reviewed supplied or derived phase plan")
    if value["phases"] != planning["phases"]:
        reject("program phases differ from the reviewed source phase plan")
    obligations = {r["source_id"]: r for r in coverage if r["disposition"] == "required"}
    if (not isinstance(value["uat_criteria"], list) or any(c not in obligations for c in value["uat_criteria"])
            or len(value["uat_criteria"]) != len(set(value["uat_criteria"]))):
        reject("UAT catalog must reference unique accepted source criteria")
    phase_ids, slice_ids = set(), set()
    for row in value["phases"]:
        if not isinstance(row, dict) or set(row) != {"id", "depends_on", "exit_criteria"}:
            reject("phase definition is invalid")
        _ids([row["id"]], PHASE)
        _ids(row["depends_on"], PHASE, empty=True)
        if row["id"] in phase_ids:
            reject("duplicate phase identity")
        phase_ids.add(row["id"])
        if (not isinstance(row["exit_criteria"], list) or not row["exit_criteria"]
                or any(not isinstance(c, str) or c not in obligations for c in row["exit_criteria"])
                or len(set(row["exit_criteria"])) != len(row["exit_criteria"])):
            reject("phase exit criteria must reference required source obligations")
    for row in value["slices"]:
        if not isinstance(row, dict) or set(row) != {"id", "phase", "depends_on", "feature_ids", "requirement_ids", "criteria", "regression_criteria", "change_kind", "implementation_coverage"}:
            reject("slice definition is invalid")
        _ids([row["id"]], SLICE)
        _ids(row["depends_on"], SLICE, empty=True)
        features = _ids(row["feature_ids"], FEATURE)
        requirements = _ids(row["requirement_ids"], REQUIREMENT)
        if row["id"] in slice_ids or not isinstance(row["phase"], str) or row["phase"] not in phase_ids:
            reject("duplicate slice or unknown phase")
        if not set(row["depends_on"]) <= slice_ids:
            reject("slice declaration order must be topological")
        slice_ids.add(row["id"])
        if not isinstance(row["change_kind"], str) or row["change_kind"] not in {"non-runtime", "runtime", "deployment", "security", "data"}:
            reject("slice change classification is invalid")
        if (not isinstance(row["criteria"], list) or not row["criteria"]
                or any(not isinstance(c, str) or c not in obligations for c in row["criteria"])
                or len(set(row["criteria"])) != len(row["criteria"])):
            reject("slice requires explicit source acceptance coverage")
        if (not isinstance(row["regression_criteria"], list)
                or any(not isinstance(c, str) or c not in obligations for c in row["regression_criteria"])
                or len(set(row["regression_criteria"])) != len(row["regression_criteria"])):
            reject("slice regression criteria must reference source obligations")
        coverage_map = row["implementation_coverage"]
        required = set(row["criteria"] + row["regression_criteria"]) - set(value["uat_criteria"])
        if (not isinstance(coverage_map, dict) or set(coverage_map) != required
                or any(not isinstance(ids, list) or not ids or any(not isinstance(item, str)
                       or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", item) is None for item in ids)
                       or len(ids) != len(set(ids)) for ids in coverage_map.values())):
            reject("implementation coverage must map every required source criterion to frozen check IDs")
        for criterion in row["criteria"]:
            if not set(obligations[criterion]["features"]) <= features or not set(obligations[criterion]["requirements"]) <= requirements:
                reject("slice mappings do not cover its declared criteria")
    check_schedule(value["phases"], value["slices"], obligations, reject)
    return value


def accepted(run_dir):
    run, objective = validate_run(run_dir)
    latest = objective["revisions"][-1]
    return run, latest, read(run_dir / latest["snapshot"])


def admit_inputs(run_dir):
    """Stage only the exact validated portable snapshot and canonical pair."""
    from workflow_state import lock
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "source")
        from workflow_objectives import _git, check_dispatch
        from workflow_process import _git_completed
        check_dispatch(run_dir)
        run, _latest, snapshot = accepted(run_dir)
        inputs = snapshot["inputs"]
        if run["owner"] != "agentic-sdlc" or inputs is None:
            reject("document admission requires accepted SDLC inputs")
        project, repo = Path(run["project_root"]), Path(run["git_root"])
        bundle = validate_bundle(project, inputs["manifest"], inputs["manifest_sha256"])
        allowed = {str(project.relative_to(repo) / p) for p in bundle["paths"] + ["docs/requirements.md", "docs/design.md"]}
        head = _git(repo, "rev-parse", "HEAD")
        changed = set()
        for arguments in (("diff", "--name-only", "--no-renames", "-z"),
                          ("diff", "--cached", "--name-only", "--no-renames", "-z"),
                          ("ls-files", "--others", "--exclude-standard", "-z")):
            result = _git_completed(["git", "-C", str(repo), *arguments], text=True, timeout=30, check=True, env=git_environment(repo))
            changed.update(filter(None, result.stdout.split("\0")))
        if changed - allowed:
            reject("input admission contains unrelated repository changes")
        _git(repo, "add", "-A")
        staged = set(filter(None, _git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z").split("\0")))
        if staged - allowed or _git(repo, "rev-parse", "HEAD") != head:
            reject("input admission scope or HEAD changed during staging")
        for relative in allowed:
            blob = _git_completed(["git", "-C", str(repo), "show", ":" + relative], timeout=30, check=True, env=git_environment(repo)).stdout
            from project_specs_lib.source_bundle import read_source
            if blob != read_source(repo, relative):
                reject("admitted index bytes differ from the reviewed source")
        return {"status": "INPUTS_ADMITTED", "paths": sorted(allowed), "head": head,
                "manifest_sha256": inputs["manifest_sha256"]}


def admit(run_dir: Path, candidate: dict, *, execution_id: str | None = None):
    from workflow_state import lock
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "program")
        run, _latest, snapshot = accepted(run_dir)
        if snapshot["completion"]["boundary"] == "local-promoted" and not run.get("automatic_outer"):
            reject("local document programs require an automatic managed outer")
        if run.get("status") in {"done", "cancelled"} or run.get("fence") not in {None, "steering"}:
            reject("terminal or cancelled programs cannot be admitted")
        if run.get("fence"):
            from workflow_objectives import _writers_quiescent
            _writers_quiescent(run_dir)
        if run["owner"] != "agentic-sdlc" or snapshot["inputs"] is None:
            reject("program admission requires accepted SDLC document inputs")
        inputs = snapshot["inputs"]
        from workflow_impact import spec_checkout
        project = spec_checkout(run_dir, Path(run["project_root"]), execution_id=execution_id)
        bundle = validate_bundle(project, inputs["manifest"], inputs["manifest_sha256"])
        validate_definition(candidate, bundle["coverage"], bundle["planning"])
        _preserve_delivered_slices(run_dir, candidate)
        if digest(candidate) != inputs["program_sha256"]:
            reject("program differs from the accepted objective; revise and replan")
        path = run_dir / "program" / (inputs["program_sha256"] + ".json")
        if path.exists():
            if read(path) != candidate:
                reject("immutable program definition changed")
        else:
            write(path, candidate, exclusive=True)
        return {"status": "PROGRAM_ADMITTED", "program_sha256": inputs["program_sha256"], **bundle}


def _preserve_delivered_slices(run_dir, candidate):
    """Completed slices cannot be relabeled as delivery of a changed contract."""
    from workflow_delivery import verify_completion_with_admission
    for path in (run_dir / "delivery").glob("*/completion.json"):
        completed, receipt = verify_completion_with_admission(run_dir, read(path))
        prior_digest = receipt["inputs"]["program_sha256"]
        prior = read(run_dir / "program" / (prior_digest + ".json"))
        if digest(prior) != prior_digest:
            reject("delivered program history changed")
        selected = completed["execution_id"]
        index = next(i for i, row in enumerate(prior["slices"]) if row["id"] == selected)
        if len(candidate["slices"]) <= index or candidate["slices"][index] != prior["slices"][index]:
            reject("completed slice definitions and order are immutable; schedule a new corrective slice")
    _preserve_started_slices(run_dir, candidate)


def _preserve_started_slices(run_dir, candidate):
    """Reservation freezes a row before resources or an assignment can exist."""
    claimed = {}
    for path in (run_dir / "program/claims").glob("*.json"):
        value = read(path)
        if (set(value) != {"schema", "execution_id", "program_sha256", "position", "slice"}
                or value["schema"] != "workflow/program-claim-v1" or value["execution_id"] != path.stem
                or SLICE.fullmatch(path.stem) is None or type(value["position"]) is not int
                or value["position"] < 0 or not isinstance(value["program_sha256"], str)
                or re.fullmatch(r"[0-9a-f]{64}", value["program_sha256"]) is None):
            reject("reserved program row is invalid")
        prior = read(run_dir / "program" / (value["program_sha256"] + ".json"))
        if (digest(prior) != value["program_sha256"] or value["position"] >= len(prior["slices"])
                or prior["slices"][value["position"]] != value["slice"] or value["slice"]["id"] != path.stem):
            reject("reserved program source changed")
        claimed[path.stem] = (value["position"], value["slice"])
    # Existing immutable bases are historical evidence for executions prepared
    # before program claims existed; never rewrite their assignments or bases.
    for path in (run_dir / "execution").glob("SLICE-*/coordinator.json"):
        execution = path.parent.name
        if execution in claimed:
            continue
        from workflow_impact import canonical_digest
        pointer = read(run_dir / "objective-impact/execution" / (execution + ".json"))
        identity = pointer.get("sha256")
        if (not isinstance(identity, str) or re.fullmatch(r"[0-9a-f]{64}", identity) is None
                or pointer.get("path") != f"bases/{execution}/{identity}.json"):
            reject("prepared program basis pointer is invalid")
        basis = read(run_dir / pointer["path"])
        if canonical_digest(basis) != identity or basis.get("execution_id") != execution:
            reject("prepared program basis changed")
        frozen = basis.get("program_basis")
        if not isinstance(frozen, dict):
            reject("prepared slice lost its program basis")
        program_sha = frozen["inputs"]["program_sha256"]
        if not isinstance(program_sha, str) or re.fullmatch(r"[0-9a-f]{64}", program_sha) is None:
            reject("prepared program identity is invalid")
        prior = read(run_dir / "program" / (program_sha + ".json"))
        if digest(prior) != program_sha:
            reject("prepared program definition changed")
        position = next((i for i, row in enumerate(prior["slices"]) if row["id"] == execution), None)
        if position is None or prior["slices"][position] != frozen["slice"]:
            reject("prepared slice is absent from its original program")
        claimed[execution] = (position, frozen["slice"])
    for execution, (position, row) in claimed.items():
        if len(candidate["slices"]) <= position or candidate["slices"][position] != row:
            reject("prepared, reserved and started slice definitions and order are immutable")


def claim_slice(run_dir, project, execution_id):
    """Called under the coordinator project lock before phase/resource effects."""
    from workflow_state import lock
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "admission", execution_id)
        if not SLICE.fullmatch(execution_id):
            return None
        # Before registration there is no candidate checkout to select. Freeze the
        # aggregate program, then publish the phase registration under the same lock.
        selected = execution_id if (run_dir / "execution" / execution_id).exists() else None
        inputs = verify_inputs(run_dir, project, execution_id=selected)
        basis = _slice_basis(run_dir, execution_id, inputs)
        program = inputs["definition"]
        value = {"schema": "workflow/program-claim-v1", "execution_id": execution_id,
                 "program_sha256": inputs["inputs"]["program_sha256"],
                 "position": program["slices"].index(basis["slice"]), "slice": basis["slice"]}
        path = run_dir / "program/claims" / (execution_id + ".json")
        if path.exists():
            previous = read(path)
            if previous["slice"] != value["slice"] or previous["position"] != value["position"]:
                reject("program claim cannot be replaced")
            return previous
        write(path, value, exclusive=True)
        return value


def verify_inputs(run_dir: Path, project: Path, *, specs=True, execution_id=None):
    run, _latest, snapshot = accepted(run_dir)
    if snapshot["inputs"] is not None and project.absolute() == Path(run["project_root"]):
        from workflow_impact import spec_checkout
        project = spec_checkout(run_dir, project, execution_id=execution_id)
    return _verify_inputs(run_dir, project, snapshot["inputs"], specs=specs)


def _verify_inputs(run_dir: Path, project: Path, inputs, *, specs=True):
    """Consume inputs freshly validated by this operation, before any effects."""
    if inputs is None:
        return None
    bundle = validate_bundle(project, inputs["manifest"], inputs["manifest_sha256"], specs=specs)
    value = read(run_dir / "program" / (inputs["program_sha256"] + ".json"))
    if digest(value) != inputs["program_sha256"]:
        reject("immutable program definition changed")
    validate_definition(value, bundle["coverage"], bundle["planning"])
    _preserve_delivered_slices(run_dir, value)
    return {"definition": value, "bundle": bundle, "inputs": inputs}


def _delivery(run_dir, slice_id):
    try:
        value = read(run_dir / "delivery" / slice_id / "completion.json")
    except FileNotFoundError as error:
        raise WorkflowError("DELIVERY_PENDING", "required predecessor has no completed delivery") from error
    except WorkflowError as error:
        if error.code == "UNSAFE_STATE" and isinstance(error.__cause__, FileNotFoundError):
            raise WorkflowError("DELIVERY_PENDING", "required predecessor has no completed delivery") from error
        raise
    if value.get("execution_id") != slice_id:
        raise WorkflowError("DELIVERY_PENDING", "prior slice completion belongs to another execution")
    from workflow_delivery import verify_completion
    verify_completion(run_dir, value)
    return digest(value)


def slice_basis(run_dir: Path, project: Path, execution_id: str, tasks=None):
    inputs = verify_inputs(run_dir, project, execution_id=execution_id)
    return _slice_basis(run_dir, execution_id, inputs, tasks)


def _slice_basis(run_dir: Path, execution_id: str, inputs, tasks=None):
    """Project independently verified program inputs; never accept public context."""
    if inputs is None:
        if SLICE.fullmatch(execution_id):
            reject("slice execution requires an accepted program")
        return None
    program = inputs["definition"]
    selected = next((r for r in program["slices"] if r["id"] == execution_id), None)
    if selected is None:
        reject("execution is not an admitted delivery slice")
    phases = {r["id"]: r for r in program["phases"]}
    proofs = {}
    for phase_id in phases[selected["phase"]]["depends_on"]:
        record = read(run_dir / "program" / "phase-exits" / (phase_id + ".json"))
        if record.get("definition_sha256") != digest(phases[phase_id]):
            reject("phase exit definition changed")
        from workflow_delivery import verify_phase_exit
        verify_phase_exit(run_dir, record, phases[phase_id])
        proofs[phase_id] = digest(record)
    # Declaration order is a stable scheduling preference, not a dependency.
    # Only positive declared edges and phase exit proofs block an independent
    # slice; retaining unresolved siblings never implies their acceptance.
    from workflow_continuation import deferred, blocked_by_deferred
    retained = deferred(run_dir)
    from workflow_unresolved_recovery import _reviewing_own_deferred_basis
    self_blocked = execution_id in retained and not _reviewing_own_deferred_basis(
        run_dir, execution_id, retained[execution_id])
    if self_blocked or blocked_by_deferred(selected, program, retained):
        raise WorkflowError("DEPENDENCY_DEFERRED", "selected slice depends on unresolved work")
    for dependency in selected["depends_on"]:
        proofs[dependency] = _delivery(run_dir, dependency)
    if tasks is not None:
        features, requirements = set(selected["feature_ids"]), set(selected["requirement_ids"])
        covered, covered_requirements = set(), set()
        for task in tasks:
            if not task.feature_ids or not set(task.feature_ids) <= features or not set(task.requirements) <= requirements:
                reject("task mappings escape frozen slice membership")
            covered.update(task.feature_ids)
            covered_requirements.update(task.requirements)
        if covered != features or covered_requirements != requirements:
            reject("slice tasks omit selected requirement or feature mappings")
    return {"inputs": inputs["inputs"], "slice": selected, "predecessor_evidence": proofs}


def completion_project(run_dir):
    """Resolve current program bytes, including a verified cleaned aggregate."""
    from workflow_objectives import _git
    run = accepted(run_dir)[0]
    if run.get("automatic_outer"):
        from workflow_projects import get
        row = get(run_dir)
        if row is not None and row["state"] == "cleaned":
            from workflow_automatic import verify_delivery
            proof = verify_delivery(run_dir)
            project = Path(proof["project_root"])
            repo = Path(_git(project, "rev-parse", "--show-toplevel"))
            suffix = "^{tree}" if row["scope"] == "." else ":" + row["scope"]
            if (_git(repo, "rev-parse", "HEAD" + suffix) != _git(repo, "rev-parse", proof["delivered_head"] + suffix)
                    or _git(repo, "status", "--porcelain", "--untracked-files=all", "--", row["scope"])):
                reject("delivered program source differs from the verified aggregate snapshot")
            return project
    from workflow_impact import spec_checkout
    return spec_checkout(run_dir, Path(run["project_root"]))


def require_complete(run_dir):
    from workflow_continuation import require_resolved
    require_resolved(run_dir)
    run, _latest, snapshot = accepted(run_dir)
    if snapshot["inputs"] is None:
        return
    program = verify_inputs(run_dir, completion_project(run_dir))
    for selected in program["definition"]["slices"]:
        _delivery(run_dir, selected["id"])
    from workflow_delivery import verify_phase_exit, completion_admission
    for phase in program["definition"]["phases"]:
        record = read(run_dir / "program" / "phase-exits" / (phase["id"] + ".json"))
        verify_phase_exit(run_dir, record, phase)
    # Phase exits can intentionally be a subset. Full project completion also
    # needs fresh evidence for every scheduled acceptance/regression obligation.
    from workflow_delivery_admission import verify_receipt
    current_basis = program["bundle"]["obligation_basis"]
    covered = set()
    for selected in program["definition"]["slices"]:
        completion = read(run_dir / "delivery" / selected["id"] / "completion.json")
        receipt = verify_receipt(run_dir, completion_admission(completion), current=False)
        covered.update(c for c in receipt["criteria"] if receipt["obligation_basis"].get(c) == current_basis.get(c))
    required = {c for s in program["definition"]["slices"] for c in s["criteria"] + s["regression_criteria"]}
    required -= set(program["definition"]["uat_criteria"])
    if not required <= covered:
        reject("current source obligations still require qualification in a corrective slice")
