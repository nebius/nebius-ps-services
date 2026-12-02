"""Immutable, content-addressed catalogs bound to registered workflow runs.

Bundles preserve catalog-relative imports. Entrypoints re-exec before owner
imports, so ordinary Python imports cannot leak back to a global installation.
"""
from pathlib import Path
from contextvars import ContextVar
import hashlib
import os
import re
import sys
import stat

from workflow_state import WorkflowError, atomic_bytes, directory, digest, lock, read, write

OWNERS = {"worktree", "implement", "maintain-project-specs", "global-context-management",
          "commit", "merge-pr", "code-review", "align", "troubleshoot",
          "test-software-in-container", "test-live-on-nebius"}
EXCLUDE = {"__pycache__", ".git", ".venv", "node_modules", "evals", "fixtures"}
_RECORD_INSPECTION = ContextVar("retained_assignment_inventory", default=None)


def require(ok, message):
    if not ok:
        raise WorkflowError("RUNTIME_INVALID", message)


def contents(path):
    """Read source bytes through pinned directories without following links."""
    with directory(path.parent) as parent:
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            before = os.fstat(descriptor)
            require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                    and before.st_nlink == 1 and not before.st_mode & 0o022
                    and before.st_size <= 4 * 1024 * 1024, "unsafe runtime source")
            with os.fdopen(os.dup(descriptor), "rb") as stream:
                data = stream.read(4 * 1024 * 1024 + 1)
            after = os.fstat(descriptor)
            bound = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            def identity(value):
                return (value.st_dev, value.st_ino, value.st_mode, value.st_uid,
                        value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
            require(identity(before) == identity(after) == identity(bound)
                    and len(data) <= 4 * 1024 * 1024, "runtime source changed during read")
            return data
        finally:
            os.close(descriptor)


def require_closure(files):
    for relative in ("worktree/scripts/workflow_intake.py", "global-context-management/scripts/trusted_runtime.py",
                     "sdlc-start/assets/hooks/lib/sdlc_state.py", "implement/SKILL.md",
                     "worktree/references/test-verification-continuation.md"):
        require(relative in files, "runtime dependency closure is incomplete")


def excluded_file(name):
    return (name.endswith(".py") and name.startswith(("test_", "test-"))
            or name.endswith(".pyc") or name.startswith(".install-"))


def inventory(catalog):
    result = {}
    for owner in sorted(catalog.iterdir()):
        if owner.name not in OWNERS and not owner.name.startswith("sdlc-"):
            continue
        if not (owner / "SKILL.md").is_file():
            continue
        for current_directory, children, files in os.walk(owner, followlinks=False):
            children[:] = [name for name in children if name not in EXCLUDE]
            for name in files:
                path = Path(current_directory) / name
                if excluded_file(name):
                    continue
                require(not path.is_symlink() and path.is_file(), "runtime closure contains an unsafe file")
                result[path.relative_to(catalog).as_posix()] = hashlib.sha256(contents(path)).hexdigest()
    require_closure(result)
    return result


def reviewed_inventory(catalog, source):
    """Bind repair files and modes to committed blobs, never ignored local files."""
    from workflow_process import _git_completed
    from workflow_state import git_environment
    require(set(source) == {"commit", "result_sha256", "repository", "scope"}
            and re.fullmatch(r"[0-9a-f]{40,64}", source["commit"]) is not None
            and re.fullmatch(r"[0-9a-f]{64}", source["result_sha256"]) is not None,
            "invalid reviewed runtime source")
    def git(*args):
        result = _git_completed(["git", "--no-replace-objects", "-C", str(catalog), *args],
                                cwd=catalog, env=git_environment(catalog), timeout=30)
        require(result.returncode == 0, "reviewed runtime Git object is unavailable")
        return result.stdout
    tree = source["commit"] + ":" + source["scope"]
    rows = {}
    for row in git("ls-tree", "--full-tree", "-r", "-z", tree).split(b"\0"):
        if not row:
            continue
        metadata, raw_path = row.split(b"\t", 1)
        mode, kind, oid = metadata.decode("ascii").split()
        rows[raw_path.decode("utf-8")] = (mode, kind, oid)
    owners = {Path(name).parts[0] for name in rows
              if len(Path(name).parts) == 2 and Path(name).name == "SKILL.md"
              and (Path(name).parts[0] in OWNERS or Path(name).parts[0].startswith("sdlc-"))}
    files, modes = {}, {}
    for relative, (mode, kind, oid) in sorted(rows.items()):
        path = Path(relative)
        if (path.parts[0] not in owners or any(part in EXCLUDE for part in path.parts[:-1])
                or excluded_file(path.name)):
            continue
        require(not path.is_absolute() and ".." not in path.parts
                and kind == "blob" and mode in {"100644", "100755"}, "unsafe reviewed runtime entry")
        data = git("cat-file", "blob", oid)
        require(len(data) <= 4 * 1024 * 1024, "reviewed runtime entry exceeds size bound")
        files[relative] = hashlib.sha256(data).hexdigest()
        modes[relative] = mode
    require_closure(files)
    return files, modes


def build(catalog, home, *, identity_catalog=None, reviewed_source=None):
    """Used by the supported installer and initial run admission."""
    catalog = Path(catalog).resolve(strict=True)
    files, modes = (reviewed_inventory(catalog, reviewed_source) if reviewed_source is not None
                    else (inventory(catalog), None))
    if modes is None:
        modes = {name: "100755" if (catalog / name).stat().st_mode & 0o111 else "100644" for name in files}
    manifest = {"schema": "workflow/runtime-bundle-v1", "files": files,
                "identity_catalog": str(identity_catalog or catalog), "modes": modes}
    if reviewed_source is not None:
        manifest["reviewed_source"] = reviewed_source
    key = digest(manifest)
    destination = home / "workflow-runtimes" / key
    with lock(home / "workflow-runtimes"):
        marker = destination / "manifest.json"
        if marker.exists():
            require(read(marker) == manifest, "existing runtime bundle differs")
        else:
            for relative, fingerprint in files.items():
                source = catalog / relative
                target = destination / "catalog" / relative
                data = contents(source)
                require(hashlib.sha256(data).hexdigest() == fingerprint, "runtime source changed during packaging")
                with directory(target.parent, create=True):
                    pass
                if target.exists():
                    require(not target.is_symlink() and target.read_bytes() == data, "interrupted runtime copy differs")
                else:
                    atomic_bytes(target, data, exclusive=True)
                executable = modes[relative] == "100755"
                target.chmod(0o500 if executable else 0o400)
            write(marker, manifest, exclusive=True)
        verify(destination, key)
    return {"sha256": key, "catalog": str(destination / "catalog")}


def verify(root, key):
    require(re.fullmatch(r"[0-9a-f]{64}", key) is not None, "invalid runtime version")
    require(root.resolve() == root and not root.is_symlink(), "unsafe runtime root")
    manifest = read(root / "manifest.json")
    require(manifest.get("schema") == "workflow/runtime-bundle-v1" and digest(manifest) == key,
            "runtime manifest digest changed")
    require("reviewed_source" not in manifest or "modes" in manifest, "reviewed runtime modes are missing")
    if "modes" in manifest:
        require(isinstance(manifest["modes"], dict) and set(manifest["modes"]) == set(manifest["files"])
                and all(mode in {"100644", "100755"} for mode in manifest["modes"].values()),
                "runtime executable mode inventory changed")
    for relative, expected in manifest["files"].items():
        path = root / "catalog" / relative
        require(not Path(relative).is_absolute() and ".." not in Path(relative).parts
                and path.resolve() == path and path.is_file() and not path.is_symlink()
                and hashlib.sha256(contents(path)).hexdigest() == expected,
                "pinned runtime dependency changed or disappeared")
        if "modes" in manifest:
            require(bool(path.stat().st_mode & 0o111) == (manifest["modes"][relative] == "100755"),
                    "runtime executable mode changed")
    actual = {p.relative_to(root / "catalog").as_posix() for p in (root / "catalog").rglob("*") if p.is_file()}
    require(actual == set(manifest["files"]), "runtime bundle contains undeclared files")
    return root / "catalog"


def immutable(path, value):
    if path.exists():
        require(read(path) == value, "immutable runtime receipt changed")
    else:
        write(path, value, exclusive=True)


def pin(run_dir):
    import workflow_projects as projects
    row = projects.get(run_dir)
    require(row is not None, "runtime pin requires registered run ownership")
    path = run_dir / "runtime/current.json"
    if path.exists():
        return binding(run_dir)
    catalog = Path(__file__).resolve().parents[2]
    source = source_provenance(catalog)
    immutable(run_dir / "runtime/provenance.json", source)
    bundle = build(catalog, Path(row["home"]))
    value = {"schema": "workflow/runtime-binding-v1", "run_id": run_dir.name,
             "git_common_dir": row["git_common_dir"], "version": bundle["sha256"],
             "generation": 1, "previous": None, "source_sha256": digest(source)}
    immutable(run_dir / "runtime/versions" / (digest(value) + ".json"), value)
    write(path, value, exclusive=True)
    return binding(run_dir)


def binding(run_dir):
    import workflow_projects as projects
    from agent_runtime import agent_home
    row = projects.get(run_dir)
    require(row is not None and Path(row["home"]) == agent_home(), "runtime run belongs to another native home")
    path = run_dir / "runtime/current.json"
    if not path.exists():
        raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "retained run needs explicit quiescent runtime adoption")
    value = read(path)
    require(value.get("schema") == "workflow/runtime-binding-v1" and value["run_id"] == run_dir.name
            and value["git_common_dir"] == row["git_common_dir"]
            and read(run_dir / "runtime/versions" / (digest(value) + ".json")) == value,
            "runtime binding has no exact owner receipt")
    require(digest(read(run_dir / "runtime/provenance.json")) == value["source_sha256"], "runtime source provenance changed")
    catalog = verify(Path(row["home"]) / "workflow-runtimes" / value["version"], value["version"])
    return {**value, "catalog": str(catalog)}


def adoption_pending(run_dir):
    """Distinguish an absent pointer from unsafe or invalid existing state."""
    with directory(run_dir) as parent:
        try:
            os.stat("runtime", dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return True
    with directory(run_dir / "runtime") as parent:
        try:
            os.stat("current.json", dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return True
    return False


def adopt(run_dir, session, candidate, *, recovery_generation=None):
    """Journal an explicit quiescent transition without resuming or rewriting plans."""
    from workflow_objectives import authorize_coordinator
    from workflow_resources import require_released
    import workflow_projects as projects
    require(set(candidate) == {"version", "previous", "review"}, "invalid runtime adoption candidate")
    key = digest(candidate)
    operation = run_dir / "runtime/adoptions" / (key + ".json")
    with lock(run_dir.parent):
        if recovery_generation is None:
            run, _ = authorize_coordinator(run_dir, session)
        else:
            from workflow_hq import authorize_recovery, require_current_verifier
            from workflow_objectives import validate_run
            authorize_recovery(run_dir, session, recovery_generation, "adopt-runtime")
            require_current_verifier(run_dir)
            run, _ = validate_run(run_dir, owner="agentic-sdlc")
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "helpers")
        from workflow_deferred_writers import repair_quiescence
        stopped = repair_quiescence(run_dir)
        require_released(run_dir)
        row = projects.get(run_dir)
        require(row is not None, "retained run has no shared workspace owner; explicit workspace migration is required")
        require(row["outer"] is not None, "retained run has no isolated checkout; migrate its execution checkpoint before runtime adoption")
        current = read(run_dir / "runtime/current.json") if (run_dir / "runtime/current.json").exists() else None
        report_path = Path(candidate["review"])
        require(not report_path.is_absolute() and ".." not in report_path.parts, "review escapes run")
        report = read(run_dir / report_path)
        require(report.get("schema") == "workflow/runtime-review-v1" and report.get("version") == candidate["version"]
                and report.get("previous") == candidate["previous"] and report.get("tests") == "passed"
                and report.get("compatibility") == "passed" and report.get("outcome") == "passed",
                "runtime adoption needs exact tests and compatibility review")
        catalog = verify(Path(row["home"]) / "workflow-runtimes" / candidate["version"], candidate["version"])
        if operation.exists():
            intent = read(operation)
            require(intent["candidate"] == candidate and intent["review_sha256"] == digest(report),
                    "runtime adoption intent changed")
            predecessor, value = intent["predecessor"], intent["version"]
            require(current in (predecessor, value), "runtime adoption pointer advanced independently")
        else:
            require(candidate["previous"] == (digest(current) if current else None), "runtime adoption predecessor changed")
            source = read(run_dir / "runtime/provenance.json") if current else source_provenance(Path(__file__).resolve().parents[2])
            if not current:
                immutable(run_dir / "runtime/provenance.json", source)
            # Retained bases keep their exact helper names. New physical paths
            # must have the same logical root; changed bytes still require the
            # existing counted helper-revision/requalification owner.
            old_catalog = Path(current["catalog"]) if current and "catalog" in current else None
            if current:
                old_catalog = Path(row["home"]) / "workflow-runtimes" / current["version"] / "catalog"
                require(identity_catalog(old_catalog) == identity_catalog(catalog), "runtime logical source identity changed")
            aliases = {}
            if current and current.get("adoption"):
                prior = read(run_dir / "runtime/adoptions" / (current["adoption"] + ".json"))
                require(prior["version"] == current and digest(prior["candidate"]) == current["adoption"],
                        "prior runtime adoption lineage changed")
                aliases.update(prior["assignment_helpers"])
            assignments = set((run_dir / "execution").rglob("assignment.json"))
            assignments.update((run_dir / "execution").glob("*/assignments/*/*.json"))
            for path in sorted(assignments):
                assignment = read(path)
                if assignment.get("run_dir") != str(run_dir):
                    continue
                from workflow_worker_contract import stable_digest
                unsigned = {key: value for key, value in assignment.items() if key != "assignment_digest"}
                require(stable_digest(unsigned) == assignment.get("assignment_digest"), "retained assignment digest changed")
                helper = Path(assignment.get("execution_helper", ""))
                roots = {identity_catalog(catalog)} | ({old_catalog} if old_catalog else set())
                require(aliases.get(assignment["assignment_digest"]) == str(helper) or any(helper == root / "worktree/scripts/workflow_transition.py" for root in roots),
                        "retained assignment has a foreign helper")
                aliases[assignment["assignment_digest"]] = str(helper)
            value = {"schema": "workflow/runtime-binding-v1", "run_id": run_dir.name,
                     "git_common_dir": row["git_common_dir"], "version": candidate["version"],
                     "generation": current["generation"] + 1 if current else 1, "previous": candidate["previous"],
                     "source_sha256": digest(source), "adoption": key}
            intent = {"schema": "workflow/runtime-adoption-v1", "candidate": candidate,
                      "predecessor": current, "version": value, "review_sha256": digest(report),
                      "assignment_helpers": aliases, "stopped_writers": stopped,
                      "qualification": {p.parent.name: {
                          "basis": read(run_dir / "objective-impact/execution" / (p.parent.name + ".json")),
                          "next_action": "Use the existing helper revision or stopped-cohort owner for blocked tasks; replan unsupported checkpoints before executing or delivering."}
                          for p in (run_dir / "execution").glob("*/coordinator.json")
                          if (run_dir / "objective-impact/execution" / (p.parent.name + ".json")).exists()}}
            write(operation, intent, exclusive=True)
        from workflow_workspace import capture, register
        if "human_checkout" not in row:
            common = Path(row["git_common_dir"])
            with lock(projects.registry(common)):
                before = read(projects.registry(common) / (run_dir.name + ".json"))
                require(before == row, "retained ownership changed during adoption")
                receipt = {"schema": "workflow/workspace-adoption-v1", "before": digest(before),
                           "human_checkout": row["source_root"], "review_sha256": digest(report)}
                path = run_dir / "workspace/adoption.json"
                if path.exists():
                    require(read(path) == receipt, "workspace adoption predecessor changed")
                else:
                    write(path, receipt, exclusive=True)
                row = {**row, "human_checkout": row["source_root"]}
                write(projects.registry(common) / (run_dir.name + ".json"), row)
        require(row["outer"] is not None, "retained execution needs an existing registered outer")
        capture(run_dir, run)
        register(run_dir, row["outer"])
        version_path = run_dir / "runtime/versions" / (digest(value) + ".json")
        if version_path.exists():
            require(read(version_path) == value, "runtime version receipt changed")
        else:
            write(version_path, value, exclusive=True)
        write(run_dir / "runtime/current.json", value)
        return {**value, "status": "ADOPTED_REQUALIFICATION_REQUIRED" if intent["qualification"] else "ADOPTED",
                "qualification": intent["qualification"]}


def assignment_helper(assignment):
    """Resolve only an exact immutable assignment admitted by version adoption."""
    helper = Path(str(assignment.get("execution_helper", "")))
    run_dir = Path(str(assignment.get("run_dir", "")))
    require(helper.is_absolute() and run_dir.is_absolute(), "assignment runtime selectors are invalid")
    if _RECORD_INSPECTION.get() == run_dir and adoption_pending(run_dir):
        # Inventory-only historical identity; never current executable bytes or
        # permission to launch this helper. The wrapper cannot yield this scope.
        from workflow_execution import sha256_json, canonical_digest
        require(assignment.get("assignment_digest") == sha256_json({
            key: value for key, value in assignment.items() if key != "assignment_digest"}),
            "historical assignment digest changed")
        fingerprint = assignment.get("basis_sha256")
        require(re.fullmatch(r"[0-9a-f]{64}", str(fingerprint)), "historical basis identity is invalid")
        basis = read(run_dir / "bases" / assignment["execution_id"] / (fingerprint + ".json"))
        require(canonical_digest(basis) == fingerprint
                and re.fullmatch(r"[0-9a-f]{64}", str(basis.get("identities", {}).get(str(helper)))),
                "historical helper has no exact frozen identity")
        return helper
    version = binding(run_dir)
    adoption = version.get("adoption")
    if adoption:
        intent = read(run_dir / "runtime/adoptions" / (adoption + ".json"))
        require(intent["version"] == {k: v for k, v in version.items() if k != "catalog"},
                "assignment runtime adoption changed")
        previous = intent["assignment_helpers"].get(assignment["assignment_digest"])
        if previous is not None:
            require(previous == str(helper), "adopted assignment helper changed")
            return Path(version["catalog"]) / "worktree/scripts/workflow_transition.py"
    relative = "worktree/scripts/workflow_transition.py"
    catalog = Path(version["catalog"])
    require(helper in {catalog / relative, identity_catalog(catalog) / relative},
            "assignment helper is outside its authenticated runtime")
    return helper


def dispatch(entrypoint, argv=None):
    """Re-exec only this catalog's entrypoint through a registered run binding."""
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--help" in raw or "-h" in raw:
        return
    argv = []
    for argument in raw:
        argv.extend(argument.split("=", 1) if argument.startswith("--") and "=" in argument else [argument])
    from workflow_state import _load_skill_support
    _load_skill_support("runtime", __file__, "worktree/scripts/workflow_runtime.py")
    from agent_runtime import agent_home
    def options(name):
        selected = []
        for index, value in enumerate(raw):
            if value == name and index + 1 < len(raw):
                selected.append(raw[index + 1])
            elif value.startswith(name + "="):
                selected.append(value[len(name) + 1:])
        return selected
    def option(name):
        values = options(name)
        return values[-1] if values else None
    run_dir = None
    for selector in ("--run-dir", "--workspace"):
        value = option(selector)
        if value is not None:
            run_dir = Path(value).expanduser().absolute()
    assignment_versions = []
    for value in options("--assignment"):
        assignment_path = Path(value).expanduser().absolute()
        assignment = read(assignment_path)
        assigned_run = Path(assignment["run_dir"])
        require(assigned_run.is_absolute() and assignment_path.is_relative_to(assigned_run / "execution"),
                "assignment dispatcher selector escapes its run")
        assignment_versions.append(binding(assigned_run))
        if run_dir is None:
            run_dir = assigned_run
    if run_dir is None and option("--project-root") and ("continue" in raw or "--revise" in raw or "observe" in raw):
        from workflow_objectives import project_context
        owner = option("--owner")
        project = Path(option("--project-root"))
        root, _, _, _ = project_context(project, agent_home(), owner)
        run_dir = root / read(root / "active-run.json")["run_id"]
    if run_dir is None:
        return
    # Adoption must be callable by the newly qualified bootstrap owner. The
    # effect itself authenticates coordinator, quiescence and exact review.
    if (Path(entrypoint).name == "workflow_intake.py" and len(argv) >= 3
            and argv[:2] == ["--owner", "agentic-sdlc"]
            and argv[2] in {"continue", "observe", "status", "hq-status", "hq-observe", "hq-arm", "hq-bind", "hq-retire-launch", "hq-control",
                            "hq-qualify-verifier", "coordinator-claim", "coordinator-resume", "coordinator-recover", "coordinator-control",
                            "recovery-finish", "recovery-author-close", "recovery-author-reconcile", "recovery-drain", "recovery-adopt-runtime",
                            "hq-allocate-support-repair", "hq-seal-support-repair", "coordinator-request-support"}):
        # HQ metadata and recovery bootstrap use the installed owner, not a
        # retained runtime which predates roles. Each effect checks exact roles.
        if argv[2] in {"recovery-author-close", "recovery-author-reconcile", "recovery-adopt-runtime", "recovery-drain"}:
            from workflow_hq import verifier
            catalog = verifier(run_dir)
            target = catalog / "worktree/scripts/workflow_intake.py"
            if target.resolve() != Path(entrypoint).resolve():
                os.execv(sys.executable, [sys.executable, "-B", str(target), *raw])
        return
    if (Path(entrypoint).name == "workflow_intake.py" and len(argv) >= 3
            and argv[0] == "--owner" and argv[1] in {"implement", "agentic-sdlc"}
            and argv[2] in {"adopt-runtime", "continue"}):
        if argv[2] == "adopt-runtime" or adoption_pending(run_dir):
            # Continue authenticates a metadata-only ownership handoff before
            # explicit adoption. It cannot allocate, acquire leases or resume.
            return
    version = binding(run_dir)
    require(all(item["catalog"] == version["catalog"] and item["version"] == version["version"]
                for item in assignment_versions), "assignment batch crosses pinned runtime versions")
    relative = Path(entrypoint).resolve().relative_to(Path(__file__).resolve().parents[2])
    target = Path(version["catalog"]) / relative
    require(target.is_file(), "entrypoint is absent from pinned runtime")
    if target.resolve() != Path(entrypoint).resolve():
        os.execv(sys.executable, [sys.executable, "-B", str(target), *raw])


def source_provenance(catalog):
    from workflow_process import _git_completed
    # A qualified inspection bundle contains immutable files, not a Git
    # checkout. Its authenticated manifest retains the logical source catalog.
    catalog = identity_catalog(catalog)
    marker = catalog / "worktree/.install-source-id"
    source = catalog
    if marker.exists():
        require(not marker.is_symlink(), "installed source marker is unsafe")
        recorded = contents(marker).decode().strip()
        require(len(recorded) <= 4096, "installed source marker exceeds its bound")
        if not recorded.startswith("local:"):
            return {"schema": "workflow/runtime-source-v1", "kind": "installed",
                    "catalog": str(catalog), "source_id": recorded, "repair_eligible": False}
        source = Path(recorded.removeprefix("local:"))
        if source.name == "worktree":
            source = source.parent
    require(source.is_absolute() and source.resolve() == source and (source / "worktree/SKILL.md").is_file(),
            "runtime source catalog is unavailable")
    # The source catalog is a separate trust domain from the product's owned
    # Git profile. Inspect only these fixed provenance selectors, with no
    # inherited transport, identity or configuration overrides. Product Git
    # commands continue to use their exact owned profile.
    observed = []
    for selector in (("--show-toplevel",), ("--path-format=absolute", "--git-common-dir"), ("HEAD",)):
        result = _git_completed(["git", "-C", str(source), "rev-parse", *selector], text=True, timeout=30,
                                env={"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                                     "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})
        require(result.returncode == 0, "runtime source provenance is unavailable")
        observed.append(result.stdout.strip())
    repo = Path(observed[0])
    common = Path(observed[1])
    require(repo.is_absolute() and repo.resolve() == repo and source.is_relative_to(repo)
            and common.is_absolute() and common.resolve() == common and common.is_dir()
            and re.fullmatch(r"[0-9a-f]{40}", observed[2]), "runtime source Git identity is invalid")
    return {"schema": "workflow/runtime-source-v1", "catalog": str(source),
            "common": observed[1],
            "scope": source.relative_to(repo).as_posix(), "repair_eligible": True, "input_head": observed[2]}


def identity_catalog(catalog):
    """Logical identity stays stable across explicitly qualified bundle locations."""
    marker = catalog.parent / "manifest.json"
    if marker.exists():
        value = read(marker)
        require(value.get("schema") == "workflow/runtime-bundle-v1" and digest(value) == catalog.parent.name,
                "runtime logical identity manifest changed")
        return Path(value["identity_catalog"])
    return catalog


def identity_name(path):
    catalog = Path(__file__).resolve().parents[2]
    return str(identity_catalog(catalog) / path.relative_to(catalog)) if path.is_relative_to(catalog) else str(path)
