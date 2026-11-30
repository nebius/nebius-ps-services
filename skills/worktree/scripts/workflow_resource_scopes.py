"""Read-only, plan-owned proofs for source-only scoped database claims.

Digests bind retained review evidence, not signatures or live resource authority.
No product file is opened by this reader, including during historical verification.
"""
import ast
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import hashlib
import json
import os
import re
import stat

from workflow_state import WorkflowError, read
from workflow_validation import digest


SCHEMA = "workflow/resource-scopes-v1"
EVIDENCE = "workflow/resource-isolation-evidence-v1"
HEADER = "Resource scopes SHA256"
SHA = re.compile(r"[a-f0-9]{64}\Z")
SCOPED = re.compile(r"resource:database:([a-z0-9][a-z0-9._:-]{0,127})\Z")
MAX_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class VerifiedSourceReads:
    """One invocation's complete proof observation, never persisted authority."""

    run_dir: Path
    execution: str
    plan: Path
    sources: tuple
    reads: tuple


def _require(condition, message):
    if not condition:
        raise WorkflowError("RESOURCE_SCOPE_INVALID", message)


def review_path(plan):
    return plan.with_suffix(plan.suffix + ".resource-scopes.json")


def validate_domains(domains):
    """Validate the new token only; old task fields and hashes remain unchanged."""
    scoped = [domain for domain in domains if domain.startswith("resource:")]
    for domain in scoped:
        match = SCOPED.fullmatch(domain)
        _require(match is not None and "runtime:" + match[1] in domains,
                 "scoped database claim requires its exact runtime domain")
    _require(len(scoped) <= 1 and len(domains) == len(set(domains)),
             "scoped database claims must be unique")
    return scoped[0].removeprefix("resource:database:") if scoped else None


def _path(run_dir, relative, prefix):
    _require(isinstance(relative, str) and relative and "\\" not in relative,
             "retained resource proof path is invalid")
    path = PurePosixPath(relative)
    _require(not path.is_absolute() and ".." not in path.parts and str(path) == relative
             and path.parts[0] == prefix, "retained resource proof escaped its owner")
    return run_dir / relative


def _raw(path, *, private=False, reads=None):
    import workflow_execution as engine
    engine._reject_symlink_components(path, "resource scope input")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(descriptor)
        _require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                 and before.st_nlink == 1 and not before.st_mode & 0o022
                 and (not private or stat.S_IMODE(before.st_mode) == 0o600)
                 and before.st_size <= MAX_BYTES, "resource scope input is unsafe or oversized")
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            raw = handle.read(MAX_BYTES + 1)
        after = os.fstat(descriptor)
        def identity(value):
            return (value.st_dev, value.st_ino, value.st_mode, value.st_uid, value.st_nlink,
                    value.st_size, value.st_mtime_ns, value.st_ctime_ns)
        _require(len(raw) <= MAX_BYTES and identity(before) == identity(after) == identity(path.lstat()),
                 "resource scope input changed during observation")
        if reads is not None:
            observation = (hashlib.sha256(raw).hexdigest(), identity(after))
            _require(path not in reads or reads[path] == observation,
                     "resource scope input changed between observations")
            reads[path] = observation
        return raw
    finally:
        os.close(descriptor)


def _json(path, *, observed=None, reads=None):
    value = read(path)
    if observed is not None or reads is not None:
        raw = _raw(path, private=True, reads=reads)
        _require(json.loads(raw) == value, "resource isolation evidence changed during observation")
    if observed is not None:
        observed["count"] += 1
        observed["bytes"] += len(raw)
        _require(observed["count"] <= 128 and observed["bytes"] <= 8 * 1024 * 1024,
                 "resource isolation evidence exceeds its total bound")
    _require(not __import__("workflow_security").contains_sensitive(json.dumps(value)),
             "resource scope review contains sensitive material")
    return value


def _sidecars(plan, *, reads=None):
    from workflow_task_acceptance import policy_path
    from workflow_validation import plan_path
    return {"acceptance_sha256": digest(_json(policy_path(plan), reads=reads)),
            "validation_sha256": digest(_json(plan_path(plan), reads=reads))}


def _reference_expression(node, depth=0):
    """Only a runtime lookup tree; no calls, literal containers or operators."""
    if depth > 16:
        return False
    if isinstance(node, ast.Name):
        return True
    if isinstance(node, ast.Attribute):
        return _reference_expression(node.value, depth + 1)
    if isinstance(node, ast.Subscript):
        return (_reference_expression(node.value, depth + 1)
                and _lookup_index(node.slice, depth + 1))
    return False


def _lookup_index(node, depth):
    if depth > 16:
        return False
    if isinstance(node, ast.Constant):
        return type(node.value) in {str, int}
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _lookup_index(node.left, depth + 1) and _lookup_index(node.right, depth + 1)
    return _reference_expression(node, depth + 1)


def _secrets_import(tree):
    """Require the direct module import and reject visible rebinding/shadowing."""
    imports = [node for node in tree.body if isinstance(node, ast.Import)
               for alias in node.names if alias.name == "secrets" and alias.asname is None]
    if len(imports) != 1:
        return False
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    public_calls = {"choice", "randbelow", "randbits", "token_bytes", "token_hex", "token_urlsafe", "compare_digest"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "secrets" and isinstance(node.ctx, (ast.Store, ast.Del)):
            return False
        if isinstance(node, ast.Name) and node.id == "secrets" and isinstance(node.ctx, ast.Load):
            attribute = parents.get(node)
            call = parents.get(attribute)
            if not (isinstance(attribute, ast.Attribute) and isinstance(attribute.ctx, ast.Load)
                    and attribute.attr in public_calls and isinstance(call, ast.Call) and call.func is attribute):
                return False
        if isinstance(node, ast.arg) and node.arg == "secrets":
            return False
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == "secrets":
            return False
        if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name == "secrets":
            return False
        if isinstance(node, ast.MatchMapping) and node.rest == "secrets":
            return False
        if type(node).__name__ in {"TypeVar", "ParamSpec", "TypeVarTuple"} and node.name == "secrets":
            return False
        if isinstance(node, ast.Import):
            for alias in node.names:
                if ((alias.asname or alias.name.split(".")[0]) == "secrets"
                        and not (alias.name == "secrets" and alias.asname is None and node in tree.body)):
                    return False
        if isinstance(node, ast.ImportFrom) and any((alias.asname or alias.name) in {"secrets", "*"} for alias in node.names):
            return False
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if any(isinstance(child, ast.Name) and child.id == "secrets" for child in ast.walk(node.value)):
                return False
    return True


def _source_screen(raw):
    """Keep the document's raw secret rules; prove only exact code match spans."""
    from project_specs_lib.contracts import SECRET_RE
    _require(b"\0" not in raw, "retained resource source contains invalid bytes")
    text = raw.decode("utf-8")
    # Overlapping matches ensure a high-confidence token inside a generic
    # assignment is still checked independently of that assignment's span.
    matches = list(re.finditer("(?=(" + SECRET_RE.pattern + "))", text))
    if not matches:
        return
    _require(not any(marker in text for marker in ("\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029")),
             "retained resource source has ambiguous line boundaries")
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError) as error:
        raise WorkflowError("RESOURCE_SCOPE_INVALID", "retained resource source has unproven sensitive matches") from error
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    prefix = re.compile(r"(?i)(?:password|passwd|secret|token|api[_-]?key|private[_-]?key)\s*=\s*")
    generation = _secrets_import(tree)
    allowed = {}

    def position(node, end=False):
        row = node.end_lineno if end else node.lineno
        column = node.end_col_offset if end else node.col_offset
        return offsets[row - 1] + len(lines[row - 1].encode("utf-8")[:column].decode("utf-8"))

    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg is not None:
            target, value = node, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target, value = node.targets[0], node.value
        else:
            continue
        if target.lineno != value.lineno or value.lineno != value.end_lineno:
            continue
        generated = (generation and isinstance(value, ast.Call) and not value.keywords
                     and isinstance(value.func, ast.Attribute) and value.func.attr == "token_urlsafe"
                     and isinstance(value.func.value, ast.Name) and value.func.value.id == "secrets"
                     and len(value.args) == 1 and isinstance(value.args[0], ast.Constant)
                     and type(value.args[0].value) is int and value.args[0].value >= 0)
        if not (isinstance(value, ast.Subscript) and _reference_expression(value) or generated):
            continue
        start, value_start, end = position(target), position(value), position(value, end=True)
        parsed = prefix.match(text, start)
        if (parsed is not None and parsed.end() == value_start
                and len(text[start:end].encode("utf-8")) <= 4096):
            allowed[start] = end
    _require(all(match.end(1) <= allowed.get(match.start(1), -1) for match in matches),
             "retained resource source contains sensitive or unproven material")


def _evidence(run_dir, execution, task, runtime, refs, observed, *, reads=None, sources=None):
    _require(isinstance(refs, list) and 1 <= len(refs) <= 8,
             "resource isolation evidence is missing or unbounded")
    paths = set()
    for ref in refs:
        _require(isinstance(ref, dict) and set(ref) == {"path", "sha256"}
                 and isinstance(ref["sha256"], str) and SHA.fullmatch(ref["sha256"]),
                 "resource isolation evidence reference is invalid")
        path = _path(run_dir, ref["path"], "evidence")
        _require(ref["path"] not in paths, "resource isolation evidence is duplicated")
        paths.add(ref["path"])
        value = _json(path, observed=observed, reads=reads)
        _require(digest(value) == ref["sha256"] and set(value) == {
            "schema", "execution_id", "task_id", "task_sha256", "runtime_id",
            "source_only", "shared_effects", "source_files", "findings"}
            and value["schema"] == EVIDENCE and value["execution_id"] == execution
            and value["task_id"] == task.task_id and value["task_sha256"] == _task_digest(task)
            and value["runtime_id"] == runtime and value["source_only"] is True
            and value["shared_effects"] == "canonical-runtime-lease",
            "resource isolation evidence does not bind the scoped task")
        inventory = value["source_files"]
        _require(isinstance(inventory, dict) and 1 <= len(inventory) <= 256,
                 "resource isolation source inventory is missing or unbounded")
        for name, source in inventory.items():
            pure = PurePosixPath(name)
            _require(name and pure.parts and not pure.is_absolute() and ".." not in pure.parts
                     and ".git" not in pure.parts and "\\" not in name and str(pure) == name
                     and isinstance(source, dict) and set(source) == {"path", "sha256"}
                     and isinstance(source["sha256"], str) and SHA.fullmatch(source["sha256"]),
                     "resource isolation source inventory is invalid")
            source_path = _path(run_dir, source["path"], "evidence")
            frozen = _raw(source_path, private=True, reads=reads)
            observed["count"] += 1
            observed["bytes"] += len(frozen)
            _require(observed["count"] <= 128 and observed["bytes"] <= 8 * 1024 * 1024
                     and hashlib.sha256(frozen).hexdigest() == source["sha256"],
                     "retained resource isolation source bytes changed or exceeded bounds")
            if sources is not None:
                _source_screen(frozen)
                _require(source_path not in sources or sources[source_path] == source["sha256"],
                         "retained resource source has inconsistent bindings")
                sources[source_path] = source["sha256"]
        _require(isinstance(value["findings"], str) and 0 < len(value["findings"].strip()) <= 8192,
                 "resource isolation findings are missing or oversized")


def _task_digest(task):
    from workflow_execution import _task_definition_digest
    return _task_definition_digest(task)


def _replacement(old, new, runtime, replaces):
    from workflow_execution import _task_json
    _require(isinstance(replaces, list)
             and all(isinstance(item, str) and item.partition(":")[0] in {"database", "migration"}
                     for item in replaces) and len(replaces) == len(set(replaces)),
             "resource replacement domains are invalid")
    if old is None:
        _require(not replaces, "resource replacement has no predecessor task")
        return
    before, after = _task_json(old), _task_json(new)
    before_domains, after_domains = before.pop("conflict_domains"), after.pop("conflict_domains")
    _require(before == after, "resource replacement changed another task obligation")
    _require(set(replaces) <= set(before_domains)
             and set(after_domains) == (set(before_domains) - set(replaces)) | {"resource:database:" + runtime},
             "resource replacement changed an unreviewed conflict domain")


def _removed_globals(old_tasks, tasks):
    from workflow_execution import SINGLETON_DOMAIN_CLASSES
    return {task.task_id: removed for task in tasks if task.task_id in old_tasks
            for removed in [{domain for domain in old_tasks[task.task_id].conflict_domains
                             if domain.partition(":")[0] in SINGLETON_DOMAIN_CLASSES}
                            - set(task.conflict_domains)] if removed}


def _preserve_scopes(old_tasks, tasks):
    for task in tasks:
        prior = old_tasks.get(task.task_id)
        if prior is not None and any(domain.startswith("resource:") for domain in prior.conflict_domains):
            protected = {domain for domain in prior.conflict_domains
                         if domain.startswith(("resource:", "runtime:"))}
            _require(protected <= set(task.conflict_domains),
                     "existing scoped resource or runtime domain cannot be removed")


def verify(run_dir, execution, plan, tasks, *, previous_plan=None):
    """Verify immutable inputs before preparation/replan, including same-plan calls."""
    import workflow_execution as engine
    try:
        return _verify(Path(run_dir), execution, Path(plan), tasks, previous_plan=previous_plan)
    except (OSError, UnicodeError, ValueError, WorkflowError) as error:
        raise engine.ExecutionError("RESOURCE_SCOPE_INVALID", str(error)) from error


def verified_source_reads(run_dir, execution, plan):
    """Expose exact reads only after the whole resource proof succeeds.

    Readiness is also called before plan locking. This reader retains the
    resource owner's existing content contract; it grants no freeze or lease.
    The caller must compare a fresh complete observation before using a result.
    """
    import workflow_execution as engine
    run_dir, plan = Path(run_dir), Path(plan)
    reads, sources = {}, {}
    try:
        _require(_path(run_dir, str(plan.relative_to(run_dir)), "plans") == plan,
                 "resource source plan is outside its owner")
        raw = _raw(plan, reads=reads)
        text = raw.decode("utf-8")
        # Ordinary readiness still accepts planning documents before task
        # parsing. Only a claimed resource review needs the typed capability.
        if not re.search(r"(?m)^- " + HEADER + r":.*$", text) and not review_path(plan).exists():
            return None
        tasks = engine.parse_locked_plan(text)
        verified = _verify(run_dir, execution, plan, tasks, previous_plan=None,
                           reads=reads, sources=sources)
        if verified is None:
            return None
        return VerifiedSourceReads(run_dir, execution, plan,
                                   tuple(sorted(sources.items())), tuple(sorted(reads.items())))
    except (OSError, UnicodeError, ValueError, WorkflowError, engine.ExecutionError) as error:
        raise WorkflowError("RESOURCE_SCOPE_INVALID", "resource source proof cannot be verified") from error


def _verify(run_dir, execution, plan, tasks, *, previous_plan, reads=None, sources=None):
    import workflow_execution as engine
    scoped = {task.task_id: (task, validate_domains(task.conflict_domains)) for task in tasks
              if any(domain.startswith("resource:") for domain in task.conflict_domains)}
    raw = _raw(plan, reads=reads)
    text = raw.decode("utf-8")
    header_area = text.split("### TASK-", 1)[0]
    headers = re.findall(r"(?m)^- " + HEADER + r": ([a-f0-9]{64})\s*$", header_area)
    mentions = re.findall(r"(?m)^- " + HEADER + r":.*$", text)
    selected_old = {}
    if previous_plan is not None:
        old_path = Path(previous_plan)
        _path(run_dir, str(old_path.relative_to(run_dir)), "plans")
        selected_old = {task.task_id: task for task in engine.parse_locked_plan(_raw(old_path, reads=reads).decode())}
        _preserve_scopes(selected_old, tasks)
    if not scoped:
        _require(not mentions and not review_path(plan).exists(), "resource review has no scoped tasks")
        _require(not _removed_globals(selected_old, tasks),
                 "global singleton removal requires an exact resource isolation review")
        return None
    _require(len(headers) == len(mentions) == 1 and len(scoped) <= 256,
             "scoped plan requires one digest-bound resource review header")
    _require(re.search(rf"(?m)^# {re.escape(execution)} Plan v[0-9]+\s*$", header_area),
             "scoped plan heading belongs to another execution")
    _require(engine.parse_locked_plan(text) == tasks, "scoped task projection changed")
    _require(_path(run_dir, str(plan.relative_to(run_dir)), "plans") == plan,
             "resource review plan is outside its owner")
    value = _json(review_path(plan), reads=reads)
    _require(digest(value) == headers[0] and set(value) == {
        "schema", "execution_id", "prior_plan", "acceptance_sha256", "validation_sha256", "tasks"}
        and value["schema"] == SCHEMA and value["execution_id"] == execution
        and isinstance(value["tasks"], dict) and set(value["tasks"]) == set(scoped),
        "resource review identity or scoped task coverage changed")
    sidecars = _sidecars(plan, reads=reads)
    _require(all(value[key] == fingerprint for key, fingerprint in sidecars.items()),
             "resource review acceptance or validation changed")
    prior = value["prior_plan"]
    old_tasks = {}
    if prior is not None:
        _require(isinstance(prior, dict) and set(prior) == {"path", "sha256"}
                 and isinstance(prior["sha256"], str) and SHA.fullmatch(prior["sha256"]),
                 "resource predecessor reference is invalid")
        old_path = _path(run_dir, prior["path"], "plans")
        _require(old_path != plan and (previous_plan is None or old_path == Path(previous_plan)),
                 "resource predecessor does not match the selected plan")
        old_raw = _raw(old_path, reads=reads)
        _require(hashlib.sha256(old_raw).hexdigest() == prior["sha256"]
                 and re.search(rf"(?m)^# {re.escape(execution)} Plan v[0-9]+\s*$", old_raw.decode()),
                 "resource predecessor changed")
        old_tasks = {task.task_id: task for task in engine.parse_locked_plan(old_raw.decode())}
        _preserve_scopes(old_tasks, tasks)
    else:
        _require(previous_plan is None, "resource replan requires its exact predecessor")
    removed = _removed_globals(old_tasks, tasks)
    _require(set(removed) <= set(scoped), "global singleton removal is outside the scoped review")
    if removed:
        _require(_sidecars(old_path, reads=reads) == sidecars, "resource replacement frozen acceptance changed")
    observed = {"count": 0, "bytes": 0}
    for task_id, (task, runtime) in scoped.items():
        row = value["tasks"][task_id]
        _require(isinstance(row, dict) and set(row) == {
            "task_sha256", "runtime_id", "replaces", "source_only", "shared_effects", "evidence"}
            and row["task_sha256"] == _task_digest(task) and row["runtime_id"] == runtime
            and row["source_only"] is True and row["shared_effects"] == "canonical-runtime-lease",
            "resource review task identity or authority is invalid")
        _replacement(old_tasks.get(task_id), task, runtime, row["replaces"])
        _require(set(row["replaces"]) == removed.get(task_id, set()),
                 "resource replacement does not explain exact singleton removals")
        _evidence(run_dir, execution, task, runtime, row["evidence"], observed,
                  reads=reads, sources=sources)
    return value
