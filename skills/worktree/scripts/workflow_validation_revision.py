"""Reviewed mechanical baseline revision checks; never execute supplied commands."""

import ast
from bisect import bisect_left, bisect_right
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import tokenize

import workflow_execution as engine
from workflow_state import digest, read

HASH = re.compile(r"[0-9a-f]{64}\Z")
DECLARATION = "workflow/validation-formatter-v1"
REVIEW = "workflow/validation-revision-review-v1"
IMPORT_REVIEW = "workflow/local-import-order-review-v1"


def require(condition, message):
    if not condition:
        raise engine.ExecutionError("REVISION_INVALID", message)


def _file(path, *, maximum=1048576, capture=False):
    engine._reject_symlink_components(path, "formatter input")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(descriptor)
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                    and before.st_size <= maximum, "formatter input must be bounded regular bytes")
            hashed, content, size = hashlib.sha256(), bytearray(), 0
            while chunk := os.read(descriptor, min(65536, maximum - size + 1)):
                size += len(chunk)
                require(size <= maximum, "formatter input exceeds byte bound")
                hashed.update(chunk)
                if capture:
                    content.extend(chunk)
            def identity(value):
                return (value.st_dev, value.st_ino, value.st_mode, value.st_nlink,
                        value.st_size, value.st_mtime_ns, value.st_ctime_ns)
            require(identity(before) == identity(os.fstat(descriptor)) == identity(path.lstat()),
                    "formatter input changed during observation")
            return bytes(content) if capture else hashed.hexdigest()
        finally:
            os.close(descriptor)
    except OSError as error:
        raise engine.ExecutionError("REVISION_INVALID", "formatter input is unavailable") from error


def _hash_file(path, *, maximum=1048576):
    return _file(path, maximum=maximum)


def _private_record(run, path, directory):
    require(isinstance(path, (str, Path)), "revision evidence path is invalid")
    path = Path(path).absolute()
    require(".." not in path.parts and path.is_relative_to(run / directory),
            "revision evidence escaped its private owner")
    _hash_file(path)
    value = read(path)
    require(isinstance(value, dict), "revision evidence must be a JSON object")
    engine._reject_sensitive_evidence(json.dumps(value, sort_keys=True))
    return value


def _syntax(content):
    require(len(content) <= 1048576, "Python baseline exceeds revision bound")
    try:
        source = content.decode("utf-8")
        tokens = []
        nesting = 0
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            tokens.append(token)
            if token.type == tokenize.OP:
                nesting += int(token.string in "([{") - int(token.string in ")]}")
            require(len(tokens) <= 32768 and nesting <= 128,
                    "Python semantic comparison exceeds token/depth bound")
        tree = ast.parse(source, type_comments=True)
        pending = [(tree, 0)]
        nodes = []
        while pending:
            node, depth = pending.pop()
            nodes.append(node)
            require(len(nodes) <= 16384 and depth <= 128,
                    "Python semantic comparison exceeds node/depth bound")
            pending.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
        compile(tree, "<validation-revision>", "exec", dont_inherit=True)
    except (UnicodeError, SyntaxError, tokenize.TokenError, ValueError, RecursionError) as error:
        raise engine.ExecutionError("REVISION_INVALID", "baseline Python cannot be compared safely") from error
    return tree, tokens, nodes


def _semantics(tree, tokens, nodes):
    # AST omits ordinary comments. Preserve their exact text and adjacent code
    # on the same physical line so a pragma cannot silently change its target.
    statements = [node for node in nodes if isinstance(node, ast.stmt)]
    starts = sorted(statements, key=lambda node: (node.lineno, node.col_offset))
    ends = sorted(statements, key=lambda node: (node.end_lineno, node.end_col_offset))
    start_lines = [node.lineno for node in starts]
    end_lines = [node.end_lineno for node in ends]
    anchors = {}
    def anchor(node):
        if node is None:
            return None
        if id(node) not in anchors:
            anchors[id(node)] = digest(ast.dump(node, include_attributes=False))
        return anchors[id(node)]
    comments = []
    for token in tokens:
        if token.type != tokenize.COMMENT:
            continue
        previous = bisect_left(end_lines, token.start[0]) - 1
        following = bisect_right(start_lines, token.end[0])
        before = ends[previous] if previous >= 0 else None
        after = starts[following] if following < len(starts) else None
        comments.append((token.string, token.line[:token.start[1]].strip(),
                         token.line[token.end[1]:].strip(),
                         anchor(before), anchor(after)))
    return {"ast_sha256": digest(ast.dump(tree, include_attributes=False)),
            "comments_sha256": digest(comments)}


def semantics(content):
    """Conservative Python oracle, including type comments and comment attachment."""
    return _semantics(*_syntax(content))


def _import_scope(value):
    """Absence preserves exact AST comparison; selection never normalizes a file."""
    if "local_import_order" not in value:
        return {}
    selected = value["local_import_order"]
    require(isinstance(selected, dict) and 1 <= len(selected) <= 32
            and set(selected) <= set(value["files"]), "local import selection is invalid")
    for name, functions in selected.items():
        path = Path(name)
        require("tests" in path.parts and path.name.startswith("test_")
                and isinstance(functions, list) and 1 <= len(functions) <= 64
                and all(isinstance(function, str)
                        and re.fullmatch(r"test_[A-Za-z0-9_]{1,120}", function) for function in functions)
                and len(set(functions)) == len(functions),
                "local import correction requires exact unique test function names")
    require(sum(map(len, selected.values())) <= 64, "local import function selection exceeds its bound")
    return selected


def _import_blocks(tree, tokens, functions):
    blocks = {}
    for name in functions:
        matches = [node for node in ast.walk(tree)
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name]
        require(len(matches) == 1 and isinstance(matches[0], ast.FunctionDef)
                and matches[0] in tree.body, "local import target must be a unique top-level test function")
        function = matches[0]
        block = []
        for node in function.body:
            if not isinstance(node, ast.ImportFrom):
                break
            block.append(node)
        require(2 <= len(block) <= 32, "local import correction requires a leading consecutive import block")
        names = []
        for node in block:
            require(node.level == 0 and node.module is not None
                    and all(alias.name != "*" for alias in node.names),
                    "local import correction excludes relative and star imports")
            names.extend(alias.asname or alias.name for alias in node.names)
        require(len(names) == len(set(names)), "local import block contains duplicate or colliding bindings")
        require(not any(token.type == tokenize.COMMENT
                        and block[0].lineno <= token.start[0] <= block[-1].end_lineno for token in tokens),
                "local import correction cannot move a commented import block")
        blocks[name] = function, block
    return blocks


def _import_order_equivalent(before, after, functions):
    """Prove only the declared permutations; this is not import-effects proof."""
    old_tree, old_tokens, old_nodes = _syntax(before)
    new_tree, new_tokens, new_nodes = _syntax(after)
    original = _import_blocks(old_tree, old_tokens, functions)
    changed = _import_blocks(new_tree, new_tokens, functions)
    for name in functions:
        _, old = original[name]
        function, new = changed[name]
        old_keys = [ast.dump(node, include_attributes=False) for node in old]
        new_keys = [ast.dump(node, include_attributes=False) for node in new]
        require(old_keys != new_keys and sorted(old_keys) == sorted(new_keys),
                "declared local imports must be a permutation of unchanged statements")
        by_key = dict(zip(new_keys, new))
        function.body[:len(new)] = [by_key[key] for key in old_keys]
    require(_semantics(old_tree, old_tokens, old_nodes) == _semantics(new_tree, new_tokens, new_nodes),
            "local import correction changed other Python semantics or comment attachment")


def declaration(run, execution, coordinator, path):
    from workflow_revision import _test_files, _raw_git
    value = _private_record(run, path, "evidence")
    require(set(value) in ({"schema", "files", "formatter", "evidence"},
                           {"schema", "files", "formatter", "evidence", "local_import_order"})
            and value["schema"] == DECLARATION, "formatter declaration is invalid")
    files = value["files"]
    require(isinstance(files, dict) and 1 <= len(files) <= 32
            and all(isinstance(name, str) and Path(name).suffix == ".py" for name in files),
            "validation revision requires one to 32 exact Python baseline paths")
    import_scope = _import_scope(value)
    before = _test_files(run, execution, coordinator, files)
    wave = read(engine.wave_path(run, execution, coordinator["active_wave"]))
    for task in wave["task_ids"]:
        assignment_path = engine.assignment_path(run, execution, wave["wave_id"], task)
        if not assignment_path.exists():
            continue
        assignment = read(assignment_path)
        engine._validate_assignment_record(assignment)
        claims = tuple(engine.WriteClaim(**row) for row in assignment["write_claims"])
        require(not any(engine._path_allowed(name, claims) for name in files),
                "baseline correction overlaps an allocated worker claim")
    integration = Path(coordinator["integration_worktree"])
    for name, row in files.items():
        require(isinstance(row, dict) and set(row) == {"before", "formatted_sha256"}
                and row["before"] == before[name]
                and isinstance(row["formatted_sha256"], str) and HASH.fullmatch(row["formatted_sha256"])
                and row["formatted_sha256"] != before[name]["sha256"],
                "formatter correction must bind changed baseline bytes")
        require(engine.sha256_bytes(_raw_git(integration, "show", coordinator["integration_head"] + ":" + name))
                == before[name]["sha256"], "selected source is not the admitted baseline")
        content = _file(integration / name, capture=True)
        semantics(content)
        if name in import_scope:
            tree, tokens, _ = _syntax(content)
            _import_blocks(tree, tokens, import_scope[name])
    verify_inputs(run, coordinator, value)
    return value


def candidates(run, execution, wave_id, writers, *, adoption=None):
    from workflow_continuation import _candidate
    values = {}
    for writer in writers:
        assignment = read(engine.assignment_path(run, execution, wave_id, writer["task_id"]))
        worker = Path(assignment["worktree"])
        expected_head = assignment["base_head"]
        if adoption is not None and "test_stopped" in adoption:
            member = next((row for row in adoption["test_stopped"]["members"]
                           if row["key"] == [execution, wave_id, writer["task_id"]]), None)
            require(member is not None, "retained test writer is absent from stopped proof")
            require(_stopped_test_member(run, tuple(member["key"]), member["state"]) == member,
                    "retained test writer provenance changed")
            expected_head = member["candidate"]["head"]
        require(engine.head(worker) == expected_head
                and engine.branch(worker) == assignment["branch"]
                and str(engine.git_common_dir(worker)) == assignment["git_common_dir"],
                "retained candidate Git identity changed")
        values[writer["task_id"]] = _candidate(worker)
    return values


def blocked_result(run, execution, wave_id, writers, authority):
    from workflow_worker_results import read_receipt, receipt_path
    matching = []
    for writer in writers:
        task = writer["task_id"]
        assignment = read(engine.assignment_path(run, execution, wave_id, task))
        state = read(engine.task_path(run, execution, wave_id, task))
        path = receipt_path(assignment, state["attempt"])
        if not path.exists() and not path.is_symlink():
            continue
        _, receipt = read_receipt(assignment, state)
        if receipt["receipt_sha256"] == authority["worker_result_receipt_sha256"]:
            require(receipt["worker_result"]["status"] == "blocked", "validation result is not blocked")
            matching.append({"task_id": task, "assignment_digest": assignment["assignment_digest"],
                             "receipt_sha256": receipt["receipt_sha256"]})
    require(len(matching) == 1, "validation authority does not bind an exact retained blocked result")
    return matching[0]


def verify_inputs(run, coordinator, value):
    """Bind the observed tool/configuration; this is not execution attestation."""
    _import_scope(value)
    tool = value.get("formatter")
    require(isinstance(tool, dict) and set(tool) == {"name", "version", "executable", "argv", "configs"}
            and all(isinstance(tool[k], str) and 0 < len(tool[k]) <= 128 for k in ("name", "version")),
            "formatter identity/version is missing")
    executable = tool["executable"]
    require(isinstance(executable, dict) and set(executable) == {"path", "sha256"}
            and isinstance(executable["path"], str) and Path(executable["path"]).is_absolute(),
            "formatter executable identity is invalid")
    require(_hash_file(Path(executable["path"]), maximum=134217728) == executable["sha256"],
            "formatter executable changed")
    require(isinstance(tool["argv"], list) and 1 <= len(tool["argv"]) <= 64
            and all(isinstance(arg, str) and 0 < len(arg) <= 4096 and "\n" not in arg and "\x00" not in arg
                    for arg in tool["argv"]), "formatter invocation is missing")
    configs = tool["configs"]
    require(isinstance(configs, dict) and len(configs) <= 32, "formatter configuration inventory is invalid")
    integration = Path(coordinator["integration_worktree"])
    from workflow_revision import _raw_git
    flags = _raw_git(integration, "ls-files", "-v", "-z").split(b"\0")
    require(not any(row and (row[:1].islower() or row[:1] == b"S") for row in flags),
            "validation revision cannot hide changes with index flags")
    scope = Path(coordinator["project_scope"])
    for name, sha in configs.items():
        relative = Path(name)
        require(isinstance(name, str) and not relative.is_absolute() and ".." not in relative.parts
                and relative.as_posix() == name and relative.is_relative_to(scope)
                and name not in value["files"], "formatter configuration escaped immutable project inputs")
        require(_hash_file(integration / name) == sha, "formatter configuration changed")
        entry = _raw_git(integration, "ls-tree", "-z", coordinator["integration_head"], "--", name).decode()
        require(re.fullmatch(r"100(?:644|755) blob [0-9a-f]{40,64}\t" + re.escape(name) + "\0", entry)
                and engine.sha256_bytes(_raw_git(integration, "show", coordinator["integration_head"] + ":" + name)) == sha,
                "formatter configuration is not immutable admitted baseline")
    evidence = value["evidence"]
    require(isinstance(evidence, dict) and set(evidence) == {"path", "sha256"},
            "formatter observation evidence is missing")
    _private_record(run, evidence["path"], "evidence")
    require(_hash_file(Path(evidence["path"])) == evidence["sha256"], "formatter observation evidence changed")


def _import_effects_review(run, reference, formatter, expected):
    require(isinstance(reference, dict) and set(reference) == {"path", "sha256"},
            "local import correction requires a bound TDD import-effects review")
    value = _private_record(run, reference["path"], "evidence")
    require(_hash_file(Path(reference["path"])) == reference["sha256"], "TDD import-effects review changed")
    scope = _import_scope(formatter)
    require(set(value) == {"schema", "formatter_sha256", "files", "functions", "reviewer_role",
                           "test_inventory_unchanged", "import_effects"}
            and value["schema"] == IMPORT_REVIEW and value["formatter_sha256"] == digest(formatter)
            and value["files"] == expected and value["functions"] == scope
            and value["reviewer_role"] == "sdlc-tdd" and value["test_inventory_unchanged"] is True
            and isinstance(value["import_effects"], dict) and set(value["import_effects"]) == set(scope),
            "TDD import-effects review does not bind the exact formatter, files and functions")
    evidence_count = 0
    for name, functions in scope.items():
        effects = value["import_effects"][name]
        require(isinstance(effects, dict) and set(effects) == set(functions),
                "TDD import-effects review omitted a declared function")
        for effect in effects.values():
            require(isinstance(effect, dict) and set(effect) == {"reason", "evidence"}
                    and isinstance(effect["reason"], str) and 0 < len(effect["reason"].strip()) <= 2048
                    and isinstance(effect["evidence"], list) and 1 <= len(effect["evidence"]) <= 8,
                    "TDD import-effects review requires a causal explanation and retained evidence")
            for evidence in effect["evidence"]:
                evidence_count += 1
                require(evidence_count <= 64, "TDD import-effects evidence exceeds its bound")
                require(isinstance(evidence, dict) and set(evidence) == {"path", "sha256"},
                        "TDD import-effects evidence reference is invalid")
                _private_record(run, evidence["path"], "evidence")
                require(_hash_file(Path(evidence["path"])) == evidence["sha256"],
                        "TDD import-effects evidence changed")


def review(run, execution, coordinator, prepared, path):
    from workflow_revision import _test_files, _raw_git
    value = _private_record(run, path, "evidence")
    declaration_value = prepared["formatter"]
    verify_inputs(run, coordinator, declaration_value)
    after = _test_files(run, execution, coordinator, prepared["validation_files"])
    expected = {name: {"before": before, "after": after[name]}
                for name, before in prepared["validation_files"].items()}
    import_scope = _import_scope(declaration_value)
    keys = {"schema", "prepare_sha256", "files", "formatter_sha256",
            "criteria_unchanged", "diff_reviewed", "source_semantics_unchanged", "reason"}
    if import_scope:
        keys.add("local_import_order_review")
    require(set(value) == keys
            and value["schema"] == REVIEW and value["prepare_sha256"] == prepared["sha256"]
            and value["formatter_sha256"] == digest(declaration_value) and value["files"] == expected
            and all(value[k] is True for k in ("criteria_unchanged", "diff_reviewed", "source_semantics_unchanged"))
            and isinstance(value["reason"], str) and 0 < len(value["reason"].strip()) <= 2048,
            "validation review lacks exact diff and unchanged behavior evidence")
    if import_scope:
        _import_effects_review(run, value["local_import_order_review"], declaration_value, expected)
    integration = Path(coordinator["integration_worktree"])
    for name, before in prepared["validation_files"].items():
        require(after[name]["mode"] == before["mode"]
                and after[name]["sha256"] == declaration_value["files"][name]["formatted_sha256"],
                "validation revision differs from frozen formatter output")
        original = _raw_git(integration, "show", prepared["parent"] + ":" + name)
        require(engine.sha256_bytes(original) == before["sha256"], "admitted baseline bytes changed")
        content = _file(integration / name, capture=True)
        if name in import_scope:
            _import_order_equivalent(original, content, import_scope[name])
        else:
            require(semantics(original) == semantics(content),
                    "formatter correction changed Python semantics or comment attachment")
    return value, after


def helper_adoption(run, execution, coordinator, authority, path, *, kind=None):
    """Admit a reviewed helper closure without changing any assignment or basis."""
    if kind == "test":
        return _test_helper_adoption(run, execution, coordinator, authority, path)
    from workflow_publication import _basis
    from workflow_support_revision import _basis as current_basis, _candidate, _review
    from workflow_worker_results import read_receipt
    _private_record(run, path, "context")
    wave_id = coordinator.get("active_wave")
    require(wave_id is not None, "helper adoption needs one exclusive blocked wave")
    wave = read(engine.wave_path(run, execution, wave_id))
    require(len(wave["task_ids"]) == 1 and wave["active_task_ids"] == wave["task_ids"],
            "helper adoption requires one exclusive blocked assignment")
    assignment = read(engine.assignment_path(run, execution, wave_id, wave["task_ids"][0]))
    state = read(engine.task_path(run, execution, wave_id, wave["task_ids"][0]))
    require(state["status"] == "running" and state["finish_intent"] is None,
            "helper adoption requires an unfinished blocked native task")
    _, blocked = read_receipt(assignment, state)
    old = read(run / "bases" / execution / (_basis(run, execution) + ".json"))
    require(engine.canonical_digest(old) == assignment["basis_sha256"] == _basis(run, execution)
            and blocked["worker_result"]["status"] == "blocked"
            and authority["worker_result_receipt_sha256"] == blocked["receipt_sha256"],
            "helper adoption lost the original blocked result or basis")
    worker = Path(assignment["worktree"])
    require(engine.head(worker) == assignment["base_head"]
            and engine.branch(worker) == assignment["branch"]
            and str(engine.git_common_dir(worker)) == assignment["git_common_dir"],
            "helper adoption candidate Git identity changed")
    engine._verify_worker_paths(worker, engine._working_paths(worker),
                                tuple(engine.WriteClaim(**v) for v in assignment["write_claims"]),
                                assignment["project_scope"], run)
    candidate = _candidate(coordinator, assignment)
    new = current_basis(run, execution, coordinator, old)
    value = _review(run, path, old, new, assignment, blocked, candidate)
    return {"review": value, "review_path": str(Path(path).absolute()), "identities": new["identities"],
            "assignment_digest": assignment["assignment_digest"], "candidate": candidate,
            "worker_result_receipt_sha256": blocked["receipt_sha256"]}


def verify_helper_adoption(run, execution, coordinator, prepared):
    from workflow_support_revision import _basis as current_basis, _candidate, _review
    from workflow_worker_results import read_receipt
    adoption = prepared["helper_adoption"]
    _private_record(run, adoption["review_path"], "context")
    if "test_stopped" in adoption:
        require(prepared["schema"] == "workflow/test-revision-prepare-v1",
                "stopped mixed-wave adoption belongs only to test revision")
        verify_test_helper_quiescence(run, execution, coordinator, adoption, prepared=prepared)
        matching = [row for row in prepared["writers"] if row["task_id"] == adoption["task_id"]]
        require(len(matching) == 1, "test helper anchor writer changed")
        writer = matching[0]
    else:
        require(len(prepared["writers"]) == 1, "helper adoption writer membership changed")
        writer = prepared["writers"][0]
    assignment = read(engine.assignment_path(run, execution, prepared["wave_id"], writer["task_id"]))
    state = read(engine.task_path(run, execution, prepared["wave_id"], writer["task_id"]))
    _, blocked = read_receipt(assignment, state)
    require(assignment["assignment_digest"] == adoption["assignment_digest"]
            and blocked["receipt_sha256"] == adoption["worker_result_receipt_sha256"],
            "helper adoption blocked provenance changed")
    old = read(run / "bases" / execution / (prepared["basis_sha256"] + ".json"))
    new = (_test_current_basis(run, execution, coordinator, old, prepared=prepared)
           if "test_stopped" in adoption else current_basis(run, execution, coordinator, old))
    # The integration now contains the deliberately authored formatting change;
    # its exact path/byte guard belongs to the revision owner. Failed worker bytes
    # must remain identical, including during interrupted seal recovery.
    candidate = _candidate(coordinator, assignment)
    require(candidate["worker"] == adoption["candidate"]["worker"], "retained candidate changed during helper adoption")
    value = _review(run, Path(adoption["review_path"]), old, new, assignment, blocked, adoption["candidate"])
    require(value == adoption["review"] and new["identities"] == adoption["identities"],
            "reviewed helper closure changed after admission")


def _stopped_test_member(run, key, state):
    """Read current-attempt evidence through exact selected assignment ancestry."""
    from workflow_task_claims import _assignment
    from workflow_worker_results import read_receipt
    from workflow_reconcile import observe_termination
    from workflow_continuation import _candidate
    assignment = _assignment(run, key, state)
    path = engine.assignment_path(run, *key)
    _, received = read_receipt(assignment, state)
    _, _, observed = observe_termination(run, *key, Path(received["termination_path"]))
    worker = Path(assignment["worktree"])
    require(worker.resolve() in engine.worktrees(Path(assignment["git_root"]))
            and engine.branch(worker) == assignment["branch"]
            and str(engine.git_common_dir(worker)) == assignment["git_common_dir"],
            "stopped test writer checkout ownership changed")
    admitted = None
    if state["status"] == "finished":
        result = read(engine.result_path(run, *key))
        engine._validate_result_record(result, assignment)
        admission = read(engine.execution_dir(run, key[0]) / "admissions" / (key[2] + ".json"))
        require(state.get("result_digest") == result["result_digest"]
                and state["attempt"] == result["attempt"]
                and state["worker_session_hash"] == result["worker_session_hash"]
                and isinstance(result.get("task_acceptance_receipt_sha256"), str)
                and HASH.fullmatch(result["task_acceptance_receipt_sha256"])
                and engine.head(worker) == result["head"] and engine.clean(worker)
                and admission == {"schema": "workflow/result-admission-v1", "task_id": key[2],
                    "assignment_digest": assignment["assignment_digest"], "result_digest": result["result_digest"],
                    "termination_sha256": engine.sha256_json(observed),
                    "termination_path": received["termination_path"], "basis_sha256": assignment["basis_sha256"]},
                "stopped admitted sibling lost its exact committed acceptance")
        admitted = {"result_sha256": digest(result), "admission_sha256": digest(admission),
                    "acceptance_sha256": result["task_acceptance_receipt_sha256"]}
    else:
        require(state["status"] == "running" and state["finish_intent"] is None
                and received["worker_result"]["status"] == "blocked"
                and engine.head(worker) == assignment["base_head"],
                "test helper adoption requires exact stopped blocked or admitted writers")
        engine._verify_worker_paths(worker, engine._working_paths(worker),
            tuple(engine.WriteClaim(**v) for v in assignment["write_claims"]), assignment["project_scope"], run)
    return {"key": list(key), "state": state, "assignment_path": str(path),
            "assignment_sha256": digest(assignment), "basis_sha256": assignment["basis_sha256"],
            "receipt_sha256": received["receipt_sha256"], "termination_sha256": digest(observed),
            "admitted": admitted, "candidate": _candidate(worker)}


def _test_helper_adoption(run, execution, coordinator, authority, path):
    from workflow_task_claims import inventory
    from workflow_publication import _basis
    from workflow_support_revision import _basis as current_basis, _candidate, _review, _helper_delta
    from workflow_validation import require_quiescent
    from workflow_resources import require_released
    from workflow_worker_results import read_receipt
    from workflow_continuation import _candidate as fingerprint
    _private_record(run, path, "context")
    require_quiescent(run)
    require_released(run)
    _test_native_inventory(run)
    _tasks, active, reserved, waves = inventory(run)
    wave_id = coordinator.get("active_wave")
    require((execution, wave_id) in waves, "test helper adoption needs its current active wave")
    selected = {key[:2] for key in active | reserved} | {(execution, wave_id)}
    members, owners, anchors = [], {}, []
    checkouts, branches = set(), set()

    def checkout(path, branch, common):
        path = Path(path)
        engine._reject_symlink_components(path, "stopped test checkout")
        require(not any(path == prior or path.is_relative_to(prior) or prior.is_relative_to(path)
                        for prior in checkouts) and (common, branch) not in branches,
                "stopped test checkout or branch ownership overlaps")
        checkouts.add(path)
        branches.add((common, branch))

    for pair in sorted(selected):
        wave, owner = waves[pair]
        require(owner["status"] == "waves_running" and owner["active_wave"] == pair[1]
                and not wave.get("integrated_task_ids") and not wave["ready_task_ids"]
                and wave["status"] not in {"integrating", "integrated", "done", "failed", "superseded"},
                "test helper adoption requires entirely allocated unmerged stopped waves")
        old = read(run / "bases" / pair[0] / (_basis(run, pair[0]) + ".json"))
        engine._factory_admission(run, owner)
        integration = Path(owner["integration_worktree"])
        require(engine.canonical_digest(old) == _basis(run, pair[0])
                and engine.head(integration) == owner["integration_head"]
                and engine.branch(integration) == owner["integration_branch"]
                and str(engine.git_common_dir(integration)) == owner["git_common_dir"]
                and integration.resolve() in engine.worktrees(Path(owner["git_root"]))
                and engine.clean(integration), "stopped execution basis or integration changed")
        checkout(integration, owner["integration_branch"], owner["git_common_dir"])
        owners[pair[0]] = {"coordinator": owner, "wave": wave, "basis_sha256": _basis(run, pair[0]),
                          "integration_candidate": fingerprint(integration)}
        for task in wave["task_ids"]:
            key = (*pair, task)
            state = read(engine.task_path(run, *key))
            member = _stopped_test_member(run, key, state)
            assignment = read(Path(member["assignment_path"]))
            checkout(assignment["worktree"], assignment["branch"], assignment["git_common_dir"])
            require(member["basis_sha256"] == _basis(run, pair[0])
                    and assignment["base_head"] == owner["integration_head"]
                    and (member["admitted"] is not None) == (task in wave["admitted_task_ids"]),
                    "stopped writer differs from its selected wave basis or partition")
            members.append(member)
            if pair[0] == execution and member["receipt_sha256"] == authority["worker_result_receipt_sha256"]:
                require(member["admitted"] is None, "test helper authority must name its blocked anchor")
                anchors.append((assignment, read_receipt(assignment, state)[1]))
    require(1 <= len(members) <= 64 and len(owners) <= 32 and len(anchors) == 1,
            "stopped test inventory or exact counted anchor is invalid")
    assignment, blocked = anchors[0]
    old = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
    candidate = _candidate(coordinator, assignment)
    new = current_basis(run, execution, coordinator, old)
    value = _review(run, path, old, new, assignment, blocked, candidate)
    for owner, entry in owners.items():
        basis = read(run / "bases" / owner / (entry["basis_sha256"] + ".json"))
        require(_helper_delta(basis, current_basis(run, owner, entry["coordinator"], basis)) == value["files"],
                "stopped peer has a different or non-helper basis delta")
    snapshot = {"records": _test_inventory_records(run), "members": members, "executions": owners,
                "active": [list(key) for key in sorted(active)], "reserved": [list(key) for key in sorted(reserved)]}
    result = {"review": value, "review_path": str(Path(path).absolute()), "identities": new["identities"],
              "assignment_digest": assignment["assignment_digest"], "candidate": candidate,
              "worker_result_receipt_sha256": blocked["receipt_sha256"], "task_id": assignment["task_id"],
              "test_stopped": snapshot}
    verify_test_helper_quiescence(run, execution, coordinator, result)
    from workflow_state import stable
    require(len(stable(result)) <= 2 * 1024 * 1024, "stopped test helper proof exceeds its bound")
    return result


def _test_inventory_records(run):
    from workflow_helper_cohort import _inventory_snapshot
    records = _inventory_snapshot(run)
    for pattern in ("execution/*/tasks/*/*.json", "execution/*/assignments/*/*.json",
                    "execution/*/current-assignments/*/*.json", "objective-impact/execution/*.json",
                    "execution/*/results/*/*.json", "execution/*/admissions/*.json"):
        records.update({str(path.relative_to(run)): digest(read(path)) for path in run.glob(pattern)})
    return records


def _test_native_inventory(run):
    """A reserved but unclaimed native session is not a stopped task."""
    launches = run / "factory/native-launches"
    observer = engine.validate_run(run)[0]["coordinator_session_sha256"]
    for path in launches.glob("*.json"):
        if path.name.endswith(".retired.json"):
            continue
        value = read(path)
        identity = path.stem
        require(HASH.fullmatch(identity) and value.get("schema") == "workflow/native-launch-v1"
                and value.get("run_id") == run.name and value.get("native_session_sha256") == identity,
                "native launch inventory is malformed")
        key = tuple(value.get(name) for name in ("execution_id", "wave_id", "task_id"))
        state = read(engine.task_path(run, *key))
        claim = run / "factory/sessions" / (identity + ".json")
        if claim.exists():
            require(read(claim) == dict(zip(("execution_id", "wave_id", "task_id", "worker_session_hash"), (*key, identity)))
                    and identity in state["worker_session_hash_history"], "native claim is outside recorded task ownership")
        else:
            retired = path.with_suffix(".retired.json")
            require(retired.exists(), "test helper adoption cannot retain an unclaimed native reservation")
            proof = read(retired)
            termination = Path(proof.get("termination_path", ""))
            require(termination.parent == engine.execution_dir(run, key[0]) / "terminations",
                    "retired native termination escaped its owner")
            observed = read(termination)
            require(proof == {"reservation_sha256": digest(value), "termination_path": str(termination),
                              "termination_sha256": digest(observed)}
                    and observed.get("schema") == "workflow/worker-termination-v1"
                    and observed.get("assignment_digest") == value.get("assignment_digest")
                    and observed.get("worker_session_hash") == identity and observed.get("status") == "terminated"
                    and observed.get("observer_session_hash") == observer
                    and observed.get("native_handle") and observed.get("observation"),
                    "retired native reservation lacks exact termination")
    for path in (run / "factory/sessions").glob("*.json"):
        value = read(path)
        key = tuple(value.get(name) for name in ("execution_id", "wave_id", "task_id"))
        require(value.get("worker_session_hash") == path.stem
                and path.stem in read(engine.task_path(run, *key))["worker_session_hash_history"]
                and (launches / path.name).exists(), "native claim is unbound to its task reservation")


def _test_commit_projection(run, execution, prepared, coordinator):
    """Authenticate Git effects before allowing their exact post-commit HEAD."""
    from workflow_revision import _directory, _read, _git
    root = _directory(run, execution, prepared["revision_id"], "test")
    intent = _read(root / "commit.json", "workflow/test-revision-commit-v1")
    integration = Path(coordinator["integration_worktree"])
    head = engine.head(integration)
    require(intent.get("revision_id") == prepared["revision_id"] and intent.get("parent") == prepared["parent"]
            and intent.get("prepare_sha256") == prepared["sha256"]
            and isinstance(intent.get("review_sha256"), str) and HASH.fullmatch(intent["review_sha256"])
            and _git(integration, "rev-list", "--parents", "-n", "1", head).split() == [head, prepared["parent"]]
            and _git(integration, "rev-parse", head + "^{tree}") == intent.get("tree")
            and _git(integration, "show", "-s", "--format=%s", head) == intent.get("message")
            and engine.clean(integration), "test helper commit is not its exact journaled clean direct child")
    sealed = root / "sealed.json"
    if sealed.exists():
        value = _read(sealed, "workflow/test-revision-sealed-v1")
        require(value.get("head") == head and all(value.get(name) == intent.get(name) for name in
                ("revision_id", "parent", "tree", "message", "prepare_sha256", "review_sha256")),
                "test helper sealed projection differs from its commit")
        return value
    return None


def _test_current_basis(run, execution, coordinator, old, *, prepared=None):
    from workflow_support_revision import _basis as current_basis
    if engine.head(Path(coordinator["integration_worktree"])) == coordinator["integration_head"]:
        return current_basis(run, execution, coordinator, old)
    require(prepared is not None, "stopped execution integration advanced without its test intent")
    _test_commit_projection(run, execution, prepared, coordinator)
    import workflow_impact as impact
    project = Path(coordinator["selected_project_root"])
    receipt, receipt_sha = impact.verify_current(run, project, execution_id=execution)
    return impact._execution_basis(run, execution, coordinator["plan_digest"], project, receipt, receipt_sha,
                                   input_digest=old["input_dependencies_sha256"], strict_head=False)


def verify_test_helper_quiescence(run, execution, coordinator, adoption, *, prepared=None):
    """Only this exact test intent may explain its partial retirement projections."""
    from workflow_publication import _basis
    from workflow_support_revision import _helper_delta
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    require_quiescent(run)
    require_released(run)
    _test_native_inventory(run)
    require(isinstance(adoption, dict) and isinstance(adoption.get("test_stopped"), dict),
            "test helper adoption has no exact stopped inventory")
    snapshot = adoption["test_stopped"]
    entry = snapshot["executions"][execution]
    wave_id, original_wave = entry["wave"]["wave_id"], entry["wave"]
    expected_records = dict(snapshot["records"])
    projected_wave = None
    if prepared is not None:
        from workflow_revision import _directory, _read
        require(_read(_directory(run, execution, prepared["revision_id"], "test") / "prepare.json",
                      "workflow/test-revision-prepare-v1") == prepared
                and prepared["helper_adoption"] == adoption and prepared["execution_id"] == execution
                and prepared["wave_id"] == wave_id, "stopped inventory is not the exact persisted test intent")
        require({row["task_id"] for row in prepared["writers"]} == set(original_wave["task_ids"]),
                "test retirement differs from complete original writer membership")
        projected_wave = {**original_wave, "status": "superseded", "ready_task_ids": [], "active_task_ids": [],
                          "superseded_task_ids": list(original_wave["task_ids"]), "test_revision_id": prepared["revision_id"]}
    for member in snapshot["members"]:
        key = tuple(member["key"])
        state = read(engine.task_path(run, *key))
        if state != member["state"]:
            require(prepared is not None and key[:2] == (execution, wave_id)
                    and state == {**member["state"], "status": "superseded"},
                    "stopped writer state or native ownership changed")
            row = next((row for row in prepared["writers"] if row["task_id"] == key[2]), None)
            require(row is not None and read(run / row["proof_path"]) == row["proof"]
                    and row["proof"]["prior_status"] == member["state"]["status"]
                    and row["proof"]["assignment_digest"] == read(Path(member["assignment_path"]))["assignment_digest"]
                    and row["proof"]["termination_sha256"] == member["termination_sha256"],
                    "partial retirement lacks its exact original writer proof")
            expected_records[str(engine.task_path(run, *key).relative_to(run))] = digest(state)
        require(_stopped_test_member(run, key, member["state"]) == member,
                "stopped writer candidate, admission or current-attempt evidence changed")
    wave = read(engine.wave_path(run, execution, wave_id))
    require(wave == original_wave or projected_wave is not None and wave == projected_wave,
            "test wave changed outside its exact retirement")
    if wave != original_wave:
        from workflow_reconcile import validate_retained_wave
        validate_retained_wave(run, execution, wave)
        require(all(read(engine.task_path(run, *member["key"]))["status"] == "superseded"
                    for member in snapshot["members"] if member["key"][:2] == [execution, wave_id]),
                "retired wave hides an unretired writer")
        expected_records[str(engine.wave_path(run, execution, wave_id).relative_to(run))] = digest(wave)
    expected_coordinator = entry["coordinator"]
    if prepared is not None and coordinator != expected_coordinator:
        # The coordinator owner stamps each successful atomic save. Its clock
        # is not authority; all other fields must be the exact owner projection.
        require(engine._time_value(coordinator.get("updated_at"), "test coordinator update")
                >= engine._time_value(expected_coordinator.get("updated_at"), "original coordinator update"),
                "test coordinator update predates its preparation")
        projected_coordinator = {**expected_coordinator, "updated_at": coordinator["updated_at"]}
        allowed = [{**projected_coordinator, "status": "test_revision_pending",
                    "active_wave": None, "test_revision_id": prepared["revision_id"]}]
        if (engine.execution_dir(run, execution) / "test-revisions" / prepared["revision_id"] / "sealed.json").exists():
            sealed = _test_commit_projection(run, execution, prepared, coordinator)
            history = list(expected_coordinator.get("test_revisions", []))
            if sealed["sha256"] not in history:
                history.append(sealed["sha256"])
            allowed.append({**projected_coordinator, "status": "waves_running", "active_wave": None,
                            "integration_head": sealed["head"], "test_revision_id": None, "test_revisions": history})
        require(wave == projected_wave and coordinator in allowed,
                "test coordinator changed outside its retirement")
        expected_records[str(engine.coordinator_path(run, execution).relative_to(run))] = digest(coordinator)
    observed_records = _test_inventory_records(run)
    if "shared_allocation" in expected_records and observed_records.get("shared_allocation") != expected_records["shared_allocation"]:
        original = expected_records["shared_allocation"]
        retired = {"/".join(member["key"]) for member in snapshot["members"]
                   if member["key"][:2] == [execution, wave_id]}
        require(projected_wave is not None and wave == projected_wave
                and observed_records.get("shared_allocation") == {**original,
                    "workers": sorted(set(original["workers"]) - retired)},
                "global allocation changed outside exact stopped test retirement")
        expected_records["shared_allocation"] = observed_records["shared_allocation"]
    require(observed_records == expected_records, "global stopped native or allocation inventory changed")
    for owner, frozen in snapshot["executions"].items():
        from workflow_continuation import _candidate as fingerprint
        require(_basis(run, owner) == frozen["basis_sha256"], "stopped execution selected another basis")
        basis = read(run / "bases" / owner / (frozen["basis_sha256"] + ".json"))
        current = engine._load_coordinator(run, owner)
        engine._factory_admission(run, current)
        integration = Path(current["integration_worktree"])
        require(engine.branch(integration) == current["integration_branch"]
                and str(engine.git_common_dir(integration)) == current["git_common_dir"]
                and integration.resolve() in engine.worktrees(Path(current["git_root"]))
                and (owner == execution or fingerprint(integration) == frozen["integration_candidate"]),
                "stopped peer integration or checkout ownership changed")
        require(engine.canonical_digest(basis) == frozen["basis_sha256"]
                and _helper_delta(basis, _test_current_basis(run, owner, current, basis,
                    prepared=prepared if owner == execution else None)) == adoption["review"]["files"],
                "stopped execution has unreviewed helper or semantic drift")
