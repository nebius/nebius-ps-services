#!/usr/bin/env python3
"""Local Implement/SDLC runner. Public skills prepare the compact plan contract."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import sys

sys.dont_write_bytecode = True

from local_workflow import runner  # noqa: E402 -- disable bytecode before pinned imports
from local_workflow import project, recovery, supervisor  # noqa: E402
from local_workflow.store import StoreError  # noqa: E402
from local_workflow.project_store import ProjectStoreError  # noqa: E402


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    start = commands.add_parser(
        "start", help="admit accepted work and ensure one app-session supervisor"
    )
    start.add_argument("--project-root", type=Path, required=True)
    start.add_argument("--profile", choices=("implement", "sdlc"), required=True)
    start.add_argument("--host", choices=("codex", "claude"), required=True)
    inputs = start.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--plan", type=Path)
    inputs.add_argument("--backlog", type=Path)
    start.add_argument("--max-workers", type=int, choices=range(1, 9), default=8)
    start.add_argument("--migration-receipt", type=Path)
    start.add_argument(
        "--task-budget", action="append", default=[], metavar="TASK=BUDGET"
    )
    revision = commands.add_parser(
        "revise-migration-checks",
        help="internal: correct only unstarted migration goals and verification argv",
    )
    revision.add_argument("--run-dir", type=Path, required=True)
    revision.add_argument("--plan", type=Path, required=True)
    amendment = commands.add_parser(
        "amend-recover", help="apply an authorized stopped-task recovery journal"
    )
    amendment.add_argument("--project-root", type=Path, required=True)
    amendment.add_argument("--request", type=Path, required=True)
    for name in ("execute", "deliver"):
        command = commands.add_parser(name)
        command.add_argument("--run-dir", type=Path, required=True)
    for name in ("status", "continue", "pause", "cancel", "reconnect"):
        command = commands.add_parser(name)
        command.add_argument("--project-root", type=Path, default=Path.cwd())
        command.add_argument("--profile", choices=("implement", "sdlc"))
        command.add_argument(
            "--host",
            choices=("codex", "claude"),
            default="claude" if os.environ.get("SKILLS_AGENT") == "claude" else "codex",
        )
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "start":
            mapping = {}
            for value in args.task_budget:
                key, separator, budget = value.partition("=")
                if not separator or not key or not budget or key in mapping:
                    raise runner.RunnerError(
                        "Task budget mappings must be unique TASK=BUDGET entries"
                    )
                mapping[key] = budget
            if args.backlog is not None and (mapping or args.migration_receipt):
                raise runner.RunnerError(
                    "Backlog imports carry per-item migration bindings"
                )
            backlog = (
                runner.read_json(args.backlog)
                if args.backlog
                else project.from_plan(
                    runner.read_json(args.plan),
                    migration_receipt=args.migration_receipt,
                    task_budget_map=mapping,
                )
            )
            result = project.admit(
                args.project_root,
                args.host,
                args.profile,
                backlog,
                max_workers=args.max_workers,
            )
            result["supervisor"] = supervisor.ensure(result["project_dir"], args.host)
        elif args.command == "amend-recover":
            if os.environ.get("LOCAL_WORKFLOW_CHILD") == "1":
                raise runner.RunnerError("Workers cannot amend accepted scope")
            directory = project.discover(args.project_root)
            if directory is None:
                raise runner.RunnerError("No accepted project backlog to recover")
            # Publication is deliberately separate from dispatch: a root may
            # reconcile several stopped tasks before normal continuation.
            result = recovery.apply(directory, args.request)
        elif args.command == "revise-migration-checks":
            result = runner.revise_migration_checks(
                args.run_dir, runner.read_json(args.plan)
            )
        elif args.command in {"status", "continue", "pause", "cancel", "reconnect"}:
            directory = project.discover(args.project_root)
            if directory is None:
                if args.command == "reconnect":
                    result = {"status": "no_authorized_project"}
                elif args.command == "status":
                    # A finite completed run remains inspectable after upgrade.
                    result = runner.Controller(
                        runner.discover(
                            args.project_root, args.host, profile=args.profile
                        )
                    ).status()
                else:
                    raise runner.RunnerError("No accepted project backlog; use start")
            else:
                owner = project.Project(directory)
                if args.profile and owner.config["profile"] != args.profile:
                    raise runner.RunnerError("The active project uses another profile")
                if args.command == "status":
                    result = owner.status()
                elif args.command in {"pause", "cancel", "continue"}:
                    result = owner.control(args.command)
                    if args.command in {"continue", "cancel"}:
                        result["supervisor"] = supervisor.ensure(directory, args.host)
                else:
                    if os.environ.get("LOCAL_WORKFLOW_CHILD") == "1":
                        result = {"status": "worker_reconnect_suppressed"}
                    else:
                        result = supervisor.ensure(directory, args.host)
        else:
            run_dir = (
                runner.discover(args.project_root, args.host, profile=args.profile)
                if args.command in {"status", "continue"}
                else args.run_dir
            )
            controller = runner.Controller(run_dir)
            # New installs cannot silently change an already admitted run's code.
            # Read-only status/control remain constant-size and do not audit history.
            if args.command in {"execute", "continue", "deliver"}:
                release = controller.config["release"]
                runner.verify_release(release)
                pinned = Path(release["root"]) / "worktree/scripts/workflow_local.py"
                if Path(__file__).resolve() != pinned.resolve():
                    selected = "execute" if args.command == "continue" else args.command
                    os.execv(
                        sys.executable,
                        [
                            sys.executable,
                            "-B",
                            str(pinned),
                            selected,
                            "--run-dir",
                            str(run_dir),
                        ],
                    )
                prior_handlers = {}

                def stop_owned(signum, frame):
                    controller.stop.set()
                    controller.store.cancel_run(controller.id)

                try:
                    for signum in (signal.SIGINT, signal.SIGTERM):
                        prior_handlers[signum] = signal.signal(signum, stop_owned)
                    result = (
                        controller.deliver()
                        if args.command == "deliver"
                        else controller.execute()
                    )
                finally:
                    for signum, handler in prior_handlers.items():
                        signal.signal(signum, handler)
            else:
                result = controller.status()
        print(json.dumps(result, sort_keys=True, indent=2))
        failed = result.get("status") in {
            "blocked",
            "conflict",
            "unknown",
            "changes_requested",
        }
        failed = failed or (result.get("supervisor") or {}).get("status") in {
            "blocked",
            "unknown",
            "conflict",
        }
        if args.command in {"execute", "continue", "deliver"}:
            failed = failed or result.get("state") in {"blocked", "unknown"}
        return 2 if failed else 0
    except (
        runner.RunnerError,
        runner.legacy.MigrationError,
        StoreError,
        ProjectStoreError,
        supervisor.SupervisorError,
        OSError,
        ValueError,
        KeyError,
    ) as exc:
        print(
            json.dumps(
                {"status": "blocked", "reason": runner.safe_text(exc)}, sort_keys=True
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
