#!/usr/bin/env python3
"""Private direct-objective transitions; public syntax is defined by each skill."""
from __future__ import annotations
import argparse
import json
from pathlib import Path

# BEGIN shared runtime bootstrap
def _load_skill_support(group, anchor_file, declared_path, *, source_only=False):
    import hashlib as _hashlib
    import os as _os
    from pathlib import Path as _Path
    import stat as _stat
    import sys as _sys
    from types import ModuleType as _ModuleType

    def read_source(path):
        path = _Path(_os.path.abspath(path))
        for part in (*reversed(path.parents), path):
            metadata = part.lstat()
            if _stat.S_ISLNK(metadata.st_mode):
                if metadata.st_uid != 0 or part == path:
                    raise ImportError("shared runtime path contains an unsafe symlink")
                metadata = part.stat()
            if part != path:
                sticky = metadata.st_uid == 0 and metadata.st_mode & _stat.S_ISVTX
                if (not _stat.S_ISDIR(metadata.st_mode) or metadata.st_uid not in {0, _os.getuid()}
                        or metadata.st_mode & 0o022 and not sticky):
                    raise ImportError("unsafe shared runtime ancestry")
        path = path.resolve(strict=True)
        descriptor = _os.open(path.anchor, _os.O_RDONLY | _os.O_DIRECTORY)
        try:
            for part in path.parts[1:-1]:
                child = _os.open(part, _os.O_RDONLY | _os.O_DIRECTORY | _os.O_NOFOLLOW, dir_fd=descriptor)
                _os.close(descriptor)
                descriptor = child
                metadata = _os.fstat(descriptor)
                sticky = metadata.st_uid == 0 and metadata.st_mode & _stat.S_ISVTX
                if metadata.st_uid not in {0, _os.getuid()} or metadata.st_mode & 0o022 and not sticky:
                    raise ImportError("unsafe shared runtime ancestry")
            child = _os.open(path.name, _os.O_RDONLY | _os.O_NOFOLLOW | _os.O_NONBLOCK, dir_fd=descriptor)
            try:
                before = _os.fstat(child)
                if (not _stat.S_ISREG(before.st_mode) or before.st_uid != _os.getuid()
                        or before.st_mode & 0o022 or before.st_nlink != 1 or before.st_size > 1048576):
                    raise ImportError("unsafe shared runtime source")
                data = bytearray()
                while chunk := _os.read(child, min(65536, 1048577 - len(data))):
                    data.extend(chunk)
                    if len(data) > 1048576:
                        raise ImportError("shared runtime source exceeds size limit")
                after = _os.fstat(child)
                bound = _os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
                def identity(value):
                    return (value.st_dev, value.st_ino, value.st_mode, value.st_uid,
                            value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
                if identity(before) != identity(after) or identity(after) != identity(bound):
                    raise ImportError("shared runtime source changed while reading")
                return bytes(data), identity(after)
            finally:
                _os.close(child)
        finally:
            _os.close(descriptor)

    anchor = _Path(_os.path.abspath(anchor_file))
    declared_paths = (declared_path,) if isinstance(declared_path, str) else declared_path
    candidates = []
    for declared in declared_paths:
        relative = _Path(declared)
        if tuple(anchor.parts[-len(relative.parts):]) == relative.parts:
            catalog = anchor.parents[len(relative.parts) - 1]
            candidates.append(("catalog", catalog, catalog / "global-context-management/scripts"))
    if not source_only:
        flat = anchor.parent.parent if anchor.parent.name == "lib" else anchor.parent
        candidates.append(("flat", flat, flat))
        agent = "codex" if _os.environ.get("CODEX_THREAD_ID") else _os.environ.get("SKILLS_AGENT", "codex")
        if agent not in {"codex", "claude"}:
            raise ImportError("SKILLS_AGENT must be codex or claude")
        key, default = ("CODEX_HOME", ".codex") if agent == "codex" else ("CLAUDE_CONFIG_DIR", ".claude")
        home = _Path(_os.environ.get(key, str(_Path.home() / default))).expanduser()
        if not home.is_absolute():
            raise ImportError("shared runtime home must be absolute")
        candidates.append(("flat", home / "hooks", home / "hooks"))
    for kind, root, support in candidates:
        loader_path = support / "trusted_runtime.py"
        if not loader_path.exists() and not loader_path.is_symlink():
            if ((kind == "catalog" and (support.exists() or support.is_symlink()))
                    or any((support / name).exists() or (support / name).is_symlink()
                           for name in ("agent_runtime.py", "hook_runtime.py", "task_state_permissions.py"))):
                raise ImportError("incomplete shared runtime bundle; reinstall current support")
            continue
        data, identity = read_source(loader_path)
        digest = _hashlib.sha256(data).hexdigest()
        cache_name = "_skills_trusted_runtime"
        loader = _sys.modules.get(cache_name)
        provenance = (str(loader_path), identity, digest)
        if cache_name in _sys.modules:
            if (type(loader) is not _ModuleType or getattr(loader, "_bootstrap_provenance", None) != provenance):
                raise ImportError("conflicting shared runtime loader")
        else:
            loader = _ModuleType(cache_name)
            loader.__file__ = str(loader_path)
            exec(compile(data, str(loader_path), "exec"), loader.__dict__)
            loader._bootstrap_provenance = provenance
            loader._read_source = read_source
            _sys.modules[cache_name] = loader
        return loader.load_support(group, anchor=(kind, root), source_only=source_only)
    raise ImportError("Shared skill runtime unavailable; install the complete current skill support")
# END shared runtime bootstrap
_load_skill_support('runtime', __file__, 'worktree/scripts/workflow_intake.py')
from agent_runtime import agent_home, native_session_id  # noqa: E402 — verified runtime support precedes imports
if __name__ == "__main__":
    from workflow_runtime import dispatch
    dispatch(__file__)

from workflow_state import WorkflowError, read  # noqa: E402 — verified runtime support precedes imports
from workflow_objectives import accept, continue_run, observe_binding, result, fence, authorize_coordinator, complete_run  # noqa: E402 — verified runtime support precedes imports


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--owner', choices=('implement', 'agentic-sdlc'), required=True)
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('accept', 'continue', 'observe', 'status'):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument('--project-root', type=Path, default=Path.cwd())
        if action in {'accept', 'continue'}:
            command.add_argument('--input-dependencies', type=Path)
            command.add_argument('--max-parallel-workers', type=int, default=None)
            command.add_argument('--min-available-memory-gib', type=float, default=None)
        if action == 'continue':
            command.add_argument('--takeover', type=Path)
        if action == 'accept':
            command.add_argument('--objective', type=Path, required=True)
            command.add_argument('--revise', action='store_true')
    command = sub.add_parser('fence', allow_abbrev=False)
    command.add_argument('--run-dir', type=Path, required=True)
    command.add_argument('--reason', choices=('steering', 'cancelled'), required=True)
    for action in ('hq-status', 'hq-observe', 'hq-arm', 'hq-bind', 'hq-retire-launch', 'hq-qualify-verifier',
                   'coordinator-claim', 'coordinator-resume', 'coordinator-recover', 'coordinator-control', 'recovery-finish', 'recovery-author-close', 'recovery-author-reconcile',
                   'recovery-drain', 'recovery-adopt-runtime', 'hq-allocate-support-repair',
                   'hq-seal-support-repair', 'coordinator-request-support', 'hq-control'):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument('--run-dir', type=Path, required=True)
        if action in {'hq-observe', 'hq-arm', 'hq-bind', 'hq-retire-launch', 'hq-qualify-verifier', 'recovery-finish',
                      'recovery-author-close', 'recovery-author-reconcile', 'recovery-drain', 'recovery-adopt-runtime',
                      'hq-allocate-support-repair', 'hq-seal-support-repair', 'coordinator-request-support'}:
            command.add_argument('--generation', type=int, required=True)
        if action == 'hq-control':
            command.add_argument('--generation', type=int, required=True)
            command.add_argument('--control', choices=('pause', 'cancel'), required=True)
        if action in {'hq-observe', 'hq-retire-launch', 'hq-qualify-verifier', 'recovery-drain', 'recovery-adopt-runtime',
                      'hq-allocate-support-repair', 'hq-seal-support-repair', 'coordinator-request-support'}:
            command.add_argument('--candidate', type=Path, required=True)
        if action in {'hq-bind', 'coordinator-claim'}:
            command.add_argument('--nonce', required=True)
        if action == 'hq-bind':
            command.add_argument('--target-session', required=True)
        if action in {'recovery-author-close', 'recovery-author-reconcile'}:
            command.add_argument('--operation', required=True)
            command.add_argument('--native-reference', type=Path, required=True)
            command.add_argument('--producer-source', type=Path, required=True)
    command = sub.add_parser('coordinator-revise', allow_abbrev=False)
    command.add_argument('--run-dir', type=Path, required=True)
    command.add_argument('--objective', type=Path, required=True)
    for action in ('handoff-prepare', 'handoff-arm', 'handoff-bind', 'handoff-status'):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument('--run-dir', type=Path, required=True)
        if action == 'handoff-prepare':
            command.add_argument('--candidate', type=Path, required=True)
        elif action == 'handoff-arm':
            command.add_argument('--adapter', required=True)
        elif action == 'handoff-bind':
            command.add_argument('--target-session', required=True)
    command = sub.add_parser('admit-program', allow_abbrev=False)
    command.add_argument('--run-dir', type=Path, required=True)
    command.add_argument('--candidate', type=Path, required=True)
    for action in ('allocate-support-repair', 'adopt-runtime'):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument('--run-dir', type=Path, required=True)
        command.add_argument('--candidate', type=Path, required=True)
    command = sub.add_parser('seal-support-repair', allow_abbrev=False)
    command.add_argument('--run-dir', type=Path, required=True)
    command.add_argument('--candidate', type=Path, required=True)
    for action in ('adopt-continuation-policy', 'defer-execution', 'continuation-status', 'review-unresolved'):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument('--run-dir', type=Path, required=True)
        if action == 'defer-execution':
            command.add_argument('--execution', required=True)
        if action == 'review-unresolved':
            command.add_argument('--candidate', type=Path, required=True)
    command = sub.add_parser('aggregate-correct', allow_abbrev=False)
    command.add_argument('--run-dir', type=Path, required=True)
    command.add_argument('--execution', required=True)
    for action in ('recovery-context', 'resume-diagnosis', 'recovery-operation', 'defer-recovery', 'resolve-recovery', 'diagnostic-checkpoint', 'revalidate-current-contract', 'resolve-current-contract'):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument('--run-dir', type=Path, required=True)
        if action == 'recovery-context':
            command.add_argument('--execution', required=True)
        else:
            command.add_argument('--candidate', type=Path, required=True)
    command = sub.add_parser('aggregate-record-gates', allow_abbrev=False)
    command.add_argument('--run-dir', type=Path, required=True)
    command.add_argument('--candidate', type=Path, required=True)
    command = sub.add_parser('delivery-target', allow_abbrev=False)
    command.add_argument('--run-dir', type=Path, required=True)
    command.add_argument('--candidate', type=Path, required=True)
    for action in ('uat-readiness', 'uat-recover-cleanup', 'admit-phase', 'admit-delivery', 'qualify', 'attest-delivery', 'submit-delivery', 'reconcile-delivery', 'complete-local', 'phase-exit'):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument('--run-dir', type=Path, required=True)
        if action != 'uat-recover-cleanup':
            command.add_argument('--execution', required=True)
        if action == 'qualify':
            command.add_argument('--stage', choices=('promoted', 'aggregate'), default='promoted')
        if action in {'uat-readiness', 'uat-recover-cleanup', 'admit-phase', 'qualify', 'attest-delivery', 'complete-local', 'phase-exit'}:
            command.add_argument('--candidate', type=Path, required=True)
    for action in ('admit-inputs', 'refinement-ready', 'settle-objective', 'complete', 'cancel-complete', 'retire-fenced-waves', 'resume-replanned', 'aggregate-prepare', 'aggregate-validate', 'aggregate-finish'):
        command = sub.add_parser(action, allow_abbrev=False)
        command.add_argument('--run-dir', type=Path, required=True)
        if action == 'settle-objective':
            command.add_argument('--claim', type=Path, required=True)
            command.add_argument('--execution', help='Explicit registered candidate; omitted selects aggregate specs.')
    args = parser.parse_args(argv)
    authorized_run = None
    try:
        home = agent_home()
        session = native_session_id()
        role_action = args.action.startswith('hq-') or args.action in {
            'coordinator-claim', 'coordinator-resume', 'coordinator-recover', 'coordinator-control', 'recovery-finish', 'recovery-author-close', 'recovery-author-reconcile',
            'recovery-drain', 'recovery-adopt-runtime', 'coordinator-request-support'}
        if hasattr(args, 'run_dir') and not args.action.startswith('handoff-') and not role_action:
            authorize_coordinator(args.run_dir, session, owner=args.owner)
            authorized_run = args.run_dir
        if role_action:
            if args.owner != 'agentic-sdlc':
                raise WorkflowError('OWNER_CONFLICT', 'HQ continuation is owned by SDLC')
            import workflow_hq as hq
            if args.action == 'hq-status':
                value = hq.routing_status(args.run_dir, session)
            elif args.action == 'hq-control':
                value = hq.control(args.run_dir, session, args.generation, args.control)
            elif args.action == 'hq-observe':
                value = hq.observe(args.run_dir, session, args.generation, read(args.candidate))
            elif args.action == 'hq-arm':
                value = hq.arm(args.run_dir, session, args.generation)
            elif args.action == 'hq-bind':
                value = hq.bind(args.run_dir, session, args.generation, args.nonce, args.target_session)
            elif args.action == 'hq-retire-launch':
                value = hq.retire_launch(args.run_dir, session, args.generation, read(args.candidate))
            elif args.action == 'coordinator-claim':
                value = hq.claim(args.run_dir, home, session, args.nonce)
            elif args.action == 'coordinator-resume':
                value = hq.resume(args.run_dir, home, session)
            elif args.action == 'coordinator-control':
                value = hq.consume_control(args.run_dir, session)
            elif args.action == 'coordinator-recover':
                value = hq.begin_recovery(args.run_dir, session)
            elif args.action == 'hq-qualify-verifier':
                value = hq.qualify_verifier(args.run_dir, session, args.generation, read(args.candidate))
            elif args.action == 'hq-allocate-support-repair':
                from workflow_support_workspace import allocate
                value = allocate(args.run_dir, session, read(args.candidate), hq_generation=args.generation)
            elif args.action == 'hq-seal-support-repair':
                from workflow_support_repair import seal
                value = seal(args.run_dir, session, read(args.candidate), hq_generation=args.generation)
            elif args.action == 'coordinator-request-support':
                roles = hq.current(args.run_dir)
                if roles is None or roles['coordinator_generation'] != args.generation:
                    raise WorkflowError('OWNERSHIP_INVALID', 'coordinator request generation changed')
                value = hq.request_support(args.run_dir, session, read(args.candidate),
                                           recovery_generation=args.generation if roles['mode'] == 'recovering' else None)
            elif args.action in {'recovery-author-close', 'recovery-author-reconcile'}:
                from workflow_author_recovery import close
                value = close(args.run_dir, args.operation, read(args.native_reference), args.producer_source,
                              session=session, generation=args.generation, failed=args.action == 'recovery-author-reconcile')
            elif args.action == 'recovery-drain':
                from workflow_recovery_drain import drain
                value = drain(args.run_dir, session, args.generation, read(args.candidate))
            elif args.action == 'recovery-adopt-runtime':
                from workflow_runtime import adopt
                value = adopt(args.run_dir, session, read(args.candidate), recovery_generation=args.generation)
            else:
                value = hq.finish(args.run_dir, session, args.generation)
        elif args.action.startswith('handoff-'):
            if args.owner != 'agentic-sdlc':
                raise WorkflowError('OWNER_CONFLICT', 'coordinator renewal is owned by Agentic SDLC')
            import workflow_handoff
            if args.action == 'handoff-prepare':
                value = workflow_handoff.prepare(args.run_dir, session, read(args.candidate))
            elif args.action == 'handoff-arm':
                value = workflow_handoff.arm(args.run_dir, session, args.adapter)
            elif args.action == 'handoff-bind':
                value = workflow_handoff.bind(args.run_dir, session, args.target_session)
            else:
                value = workflow_handoff.status(args.run_dir)
        elif args.action == 'status':
            if args.owner == 'agentic-sdlc':
                from workflow_hq import project_status
                value = project_status(args.project_root.absolute(), home, session)
            else:
                from workflow_automatic import status
                value = status(args.project_root.absolute(), home)
        elif args.action == 'allocate-support-repair':
            from workflow_support_workspace import allocate
            value = allocate(args.run_dir, session, read(args.candidate))
        elif args.action == 'adopt-runtime':
            from workflow_runtime import adopt
            value = adopt(args.run_dir, session, read(args.candidate))
        elif args.action == 'seal-support-repair':
            from workflow_support_repair import seal
            value = seal(args.run_dir, session, read(args.candidate))
        elif args.action in {'adopt-continuation-policy', 'defer-execution', 'continuation-status', 'review-unresolved'}:
            if args.owner != 'agentic-sdlc':
                raise WorkflowError('OWNER_CONFLICT', 'unresolved scheduling belongs to Agentic SDLC')
            import workflow_continuation
            if args.action == 'adopt-continuation-policy':
                value = workflow_continuation.adopt(args.run_dir, session)
            elif args.action == 'defer-execution':
                value = workflow_continuation.defer_execution(args.run_dir, session, args.execution)
            elif args.action == 'review-unresolved':
                value = workflow_continuation.review(args.run_dir, session, read(args.candidate))
            else:
                value = workflow_continuation.status(args.run_dir)
        elif args.action in {'recovery-context', 'resume-diagnosis', 'recovery-operation', 'defer-recovery', 'resolve-recovery', 'diagnostic-checkpoint', 'revalidate-current-contract', 'resolve-current-contract'}:
            if args.owner != 'agentic-sdlc':
                raise WorkflowError('OWNER_CONFLICT', 'unresolved recovery belongs to Agentic SDLC')
            import workflow_unresolved_recovery as recovery
            import workflow_current_revalidation as current_contract
            if args.action == 'recovery-context':
                value = recovery.context(args.run_dir, args.execution, session)
            else:
                operation = {'resume-diagnosis': recovery.resume, 'recovery-operation': recovery.operate,
                             'defer-recovery': recovery.defer, 'resolve-recovery': recovery.resolve,
                             'diagnostic-checkpoint': recovery.checkpoint,
                             'revalidate-current-contract': current_contract.admit,
                             'resolve-current-contract': current_contract.resolve}[args.action]
                value = operation(args.run_dir, session, read(args.candidate))
        elif args.action == 'aggregate-correct':
            from workflow_automatic import begin_correction
            value = begin_correction(args.run_dir, session, args.execution)
        elif args.action == 'aggregate-record-gates':
            from workflow_aggregation_gates import record
            value = record(args.run_dir, session, read(args.candidate))
        elif args.action == 'uat-readiness':
            from workflow_uat import declare_readiness
            value = declare_readiness(args.run_dir, read(args.candidate))
        elif args.action == 'uat-recover-cleanup':
            from workflow_qualification import recover_cleanup
            value = recover_cleanup(args.run_dir, read(args.candidate))
        elif args.action == 'admit-phase':
            from workflow_delivery_admission import admit
            value = admit(args.run_dir, args.execution, checks=read(args.candidate)['checks'])
        elif args.action == 'admit-delivery':
            from workflow_delivery_admission import admit
            value = admit(args.run_dir, args.execution)
        elif args.action == 'qualify':
            from workflow_qualification import qualify
            value = qualify(args.run_dir, args.execution, read(args.candidate), stage=args.stage)
        elif args.action in {'attest-delivery', 'submit-delivery', 'reconcile-delivery', 'complete-local', 'phase-exit'}:
            import workflow_delivery
            if args.action == 'attest-delivery':
                candidate = read(args.candidate)
                value = workflow_delivery.attest(args.run_dir, args.execution, candidate['review'], candidate['admission'])
            elif args.action == 'phase-exit':
                value = workflow_delivery.phase_exit(args.run_dir, args.execution, read(args.candidate)['admissions'])
            elif args.action == 'complete-local':
                value = workflow_delivery.complete_local(args.run_dir, args.execution, read(args.candidate)['admission'])
            else:
                value = getattr(workflow_delivery, 'submit' if args.action == 'submit-delivery' else 'reconcile')(args.run_dir, args.execution)
        elif args.action == 'admit-inputs':
            from workflow_program import admit_inputs
            value = admit_inputs(args.run_dir)
        elif args.action == 'admit-program':
            from workflow_program import admit
            value = admit(args.run_dir, read(args.candidate))
        elif args.action == 'delivery-target':
            from workflow_delivery_target import configure
            value = configure(args.run_dir, session, read(args.candidate))
        elif args.action.startswith('aggregate-'):
            from workflow_automatic import prepare_aggregation, validate_aggregation, finish_aggregation
            action = {'aggregate-prepare': prepare_aggregation, 'aggregate-validate': validate_aggregation,
                      'aggregate-finish': finish_aggregation}[args.action]
            value = action(args.run_dir, session)
        elif args.action == 'complete':
            value = complete_run(args.run_dir, session)
        elif args.action in {'cancel-complete', 'retire-fenced-waves', 'resume-replanned'}:
            import workflow_reconcile
            value = getattr(workflow_reconcile, args.action.replace('-', '_'))(args.run_dir, session)
        elif args.action in {'refinement-ready', 'settle-objective'}:
            from workflow_refinement import ready, settle
            value = (ready(args.run_dir) if args.action == 'refinement-ready' else
                     settle(args.run_dir, read(args.claim), execution_id=args.execution))
        elif args.action == 'accept':
            value = accept(args.project_root, home, args.owner, session, read(args.objective), revise=args.revise,
                           input_dependencies=read(args.input_dependencies) if args.input_dependencies else None,
                           max_parallel_workers=args.max_parallel_workers,
                           min_available_memory_gib=args.min_available_memory_gib,
                           hq_session=session if args.owner == 'agentic-sdlc' else None)
        elif args.action == 'coordinator-revise':
            from workflow_objectives import validate_run
            record, _ = validate_run(args.run_dir, owner='agentic-sdlc')
            value = accept(Path(record['project_root']), home, args.owner, session,
                           read(args.objective), revise=True)
        elif args.action == 'continue':
            if args.owner == 'agentic-sdlc':
                from workflow_hq import continue_project
                value = continue_project(args.project_root, home, session, takeover=args.takeover,
                                         input_dependencies=args.input_dependencies,
                                         max_parallel_workers=args.max_parallel_workers,
                                         min_available_memory_gib=args.min_available_memory_gib)
            else:
                value = continue_run(args.project_root, home, args.owner, session, takeover=args.takeover,
                                 input_dependencies=read(args.input_dependencies) if args.input_dependencies else None,
                                 max_parallel_workers=args.max_parallel_workers,
                                 min_available_memory_gib=args.min_available_memory_gib)
        elif args.action == 'fence':
            value = fence(args.run_dir, session, args.reason)
        elif args.owner == 'agentic-sdlc':
            from workflow_hq import project_status
            value = project_status(args.project_root, home, session)
        else:
            binding = observe_binding(home, args.owner, session, args.project_root)
            value = {'status': 'UNBOUND'} if binding is None else result(*binding, 'BOUND')
    except (WorkflowError, OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        value = {'status': 'blocked', 'code': getattr(error, 'code', 'STATE_INVALID'), 'error': str(error)}
        if authorized_run is not None:
            from workflow_delivery_guidance import attach
            value = attach(authorized_run, value, [str(error)])
        print(json.dumps(value))
        return 2
    # Aggregation observes its own finally boundary, including partial effects.
    # A second CLI observation repeats a full snapshot even when no event is added.
    observed_by_owner = {'aggregate-prepare', 'aggregate-validate', 'aggregate-finish', 'aggregate-correct'}
    if (args.owner in {'agentic-sdlc', 'implement'} and hasattr(args, 'run_dir')
            and not role_action
            and args.action not in {'status', 'observe', 'handoff-status'} | observed_by_owner):
        try:
            from workflow_statistics import safe_record
            safe_record(args.run_dir, args.action)
        except Exception:
            pass  # Preserve the successful product response.
    if authorized_run is not None:
        from workflow_delivery_guidance import attach
        value = attach(authorized_run, value, value.get('reasons', ()))
    print(json.dumps(value, indent=2, sort_keys=True))
    if args.action == 'recovery-operation' and value.get('payload', {}).get('error') is not None:
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
