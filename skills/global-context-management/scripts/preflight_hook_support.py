"""Check retained flat-hook dependencies before replacing shared support.

Inspect literal manifests and bootstrap calls only; never execute installed
hooks or grant authority from their contents.
"""

from __future__ import annotations

import argparse
import ast
import os
import stat
from pathlib import Path


def safe_file(path: Path) -> bool:
    try:
        info = path.lstat()
        return (
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and info.st_nlink == 1
            and not info.st_mode & 0o022
            and not any(parent.is_symlink() for parent in path.parents)
        )
    except OSError:
        return False


def check(support: Path, home: Path, bundles: list[Path]) -> None:
    hooks = home / "hooks"
    context_source = support.parent / "assets/global_context_state.py.template"
    if not safe_file(context_source):
        raise ValueError("Unsafe or missing shared hook dependency: global_context_state.py")
    manifest = ast.parse((support / "trusted_runtime.py").read_text())
    values = {
        target.id: ast.literal_eval(node.value)
        for node in manifest.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name) and target.id in {"_GROUPS", "_SOURCES"}
    }
    groups, sources = values["_GROUPS"], values["_SOURCES"]
    supplied = {
        path.relative_to(bundle).as_posix().removesuffix(".template"): path
        for bundle in bundles
        for path in bundle.rglob("*")
        if path.name.endswith((".py", ".py.template"))
    }
    selected_context = supplied.get("global_context_state.py")
    if selected_context is not None and (
        not safe_file(selected_context) or selected_context.read_bytes() != context_source.read_bytes()
    ):
        raise ValueError("Selected context-state payload differs from its canonical shared source")
    supplied["global_context_state.py"] = context_source
    for path in support.glob("*.py"):
        if path.name in {
            "agent_runtime.py",
            "hook_runtime.py",
            "trusted_runtime.py",
            "task_state_permissions.py",
            "git_environment.py",
        }:
            supplied[path.name] = path
    if not hooks.is_dir():
        return
    for consumer in hooks.glob("*.py"):
        if consumer.name in supplied:
            continue
        if not safe_file(consumer):
            raise ValueError(
                "Unsafe retained hook; repair its ownership before installation"
            )
        for node in ast.walk(ast.parse(consumer.read_text())):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_load_skill_support"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                continue
            group = node.args[0].value
            if group not in groups:
                raise ValueError("Retained hook requires an unavailable support group")
            for name in groups[group]:
                filename = Path(sources[name]).name
                relative = (
                    "lib/" + filename
                    if name.startswith("lib")
                    else filename.removesuffix(".template")
                )
                if not safe_file(supplied.get(relative, hooks / relative)):
                    raise ValueError(
                        f"Incomplete retained hook support: {relative}; include its owning hook bundle "
                        "(for local workflow hooks, --skill worktree) with --skill global-context-management"
                    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--support", required=True, type=Path)
    parser.add_argument("--home", required=True, type=Path)
    parser.add_argument("--bundle", action="append", type=Path, default=[])
    args = parser.parse_args()
    try:
        check(args.support, args.home, args.bundle)
    except (OSError, ValueError, SyntaxError, KeyError, TypeError) as error:
        # Parser errors may include installed source text; expose only fixed
        # preflight diagnostics, never exception representations.
        message = (
            str(error)
            if type(error) is ValueError
            else "Invalid shared support closure"
        )
        parser.exit(1, message + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
