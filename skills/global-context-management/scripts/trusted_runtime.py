"""Closed, verified support groups for personal skill installations.

The reviewed bootstrap injects its no-follow source reader before calling this
module. This module never searches ambient Python paths or executes bytecode.
"""
from __future__ import annotations

import hashlib
from importlib.machinery import ModuleSpec
from pathlib import Path
import sys
from types import ModuleType

SUPPORT_FILES = ("agent_runtime.py", "hook_runtime.py", "trusted_runtime.py", "task_state_permissions.py", "git_environment.py")
_SOURCES = {
    "git_environment": "global-context-management/scripts/git_environment.py",
    "agent_runtime": "global-context-management/scripts/agent_runtime.py",
    "hook_runtime": "global-context-management/scripts/hook_runtime.py",
    "task_state_permissions": "global-context-management/scripts/task_state_permissions.py",
    "global_context_state": "global-context-management/assets/global_context_state.py.template",
    "implement_ready_queue": "implement/assets/hooks/implement_ready_queue.py",
    "objective_acceptance": "implement/assets/hooks/objective_acceptance.py",
    "implement_heartbeat_state": "implement/assets/hooks/implement_heartbeat_state.py",
    "stop_lifecycle_arbiter": "troubleshoot/assets/hooks/stop_lifecycle_arbiter.py",
    "lib": "worktree/assets/hooks/lib/__init__.py",
    "lib.sdlc_state": "worktree/assets/hooks/lib/sdlc_state.py",
    "lib.sdlc_policy": "worktree/assets/hooks/lib/sdlc_policy.py",
    "lib.local_workflow_context": "worktree/assets/hooks/lib/local_workflow_context.py",
    "merge_gate": "merge-pr/scripts/merge_gate.py",
    "merge_recovery": "merge-pr/scripts/merge_recovery.py",
    "merge_completion": "merge-pr/scripts/merge_completion.py",
}
_GROUPS = {
    "git-environment": ("git_environment",),
    "runtime": ("git_environment", "agent_runtime",),
    "projector": ("git_environment", "agent_runtime", "hook_runtime"),
    "permissions": ("task_state_permissions",),
    "context-dependencies": ("git_environment", "agent_runtime", "task_state_permissions"),
    "global-context": ("git_environment", "agent_runtime", "task_state_permissions", "global_context_state"),
    "objective-acceptance": ("objective_acceptance",),
    "implement-heartbeat": ("git_environment", "agent_runtime", "task_state_permissions", "global_context_state", "implement_ready_queue", "objective_acceptance", "implement_heartbeat_state"),
    "stop-arbiter": ("stop_lifecycle_arbiter",),
    "sdlc-hook-state": ("git_environment", "agent_runtime", "lib", "lib.sdlc_state", "lib.sdlc_policy", "lib.local_workflow_context"),
    "protected-merge": ("merge_gate", "merge_recovery", "merge_completion"),
}
def _read_source(path):
    raise ImportError("shared support requires its verified bootstrap")


_verified: dict[str, tuple[ModuleType, str, str, tuple]] = {}
_loading: set[str] = set()


def load_support(group: str, *, anchor: tuple[str, Path], source_only: bool = False) -> dict[str, ModuleType]:
    """Load one declared group from one complete catalog or flat hook bundle."""
    kind, root = anchor
    if kind not in {"catalog", "flat"} or (source_only and kind != "catalog"):
        raise ImportError("source-only support requires the reviewed catalog")
    if group not in _GROUPS:
        raise ImportError("unknown shared support group")
    captured = {}
    for name in _GROUPS[group]:
        relative = _SOURCES[name]
        if kind == "flat":
            relative = ("lib/" + Path(relative).name if name.startswith("lib")
                        else Path(relative).name.removesuffix(".template"))
        path = root / relative
        data, identity = _read_source(path)  # injected by verified bootstrap
        digest = hashlib.sha256(data).hexdigest()
        captured[name] = (path, data, identity, digest)
        previous = sys.modules.get(name)
        if name in sys.modules:
            record = _verified.get(name)
            if record != (previous, str(path), digest, identity):
                raise ImportError("unverified or conflicting shared support module: " + name)
    added = []
    attributes = []
    try:
        for name, (path, data, identity, digest) in captured.items():
            if name in _verified:
                continue
            if name in _loading:
                raise ImportError("cyclic shared support dependency: " + name)
            module = ModuleType(name)
            module.__file__ = str(path)
            module.__package__ = name if name == "lib" else name.rpartition(".")[0]
            module.__spec__ = ModuleSpec(name, loader=None, origin=str(path), is_package=name == "lib")
            if name == "lib":
                module.__path__ = []  # only explicitly registered submodules may load
            sys.modules[name] = module
            _verified[name] = (module, str(path), digest, identity)
            added.append((name, module))
            _loading.add(name)
            try:
                exec(compile(data, str(path), "exec"), module.__dict__)
            finally:
                _loading.discard(name)
            if "." in name:
                parent_name, _, child = name.rpartition(".")
                parent = sys.modules[parent_name]
                if hasattr(parent, child):
                    raise ImportError("conflicting shared package attribute")
                setattr(parent, child, module)
                attributes.append((parent, child, module))
        return {name: sys.modules[name] for name in _GROUPS[group]}
    except BaseException:
        for parent, child, module in reversed(attributes):
            if getattr(parent, child, None) is module:
                delattr(parent, child)
        for name, module in reversed(added):
            if sys.modules.get(name) is module:
                del sys.modules[name]
            if _verified.get(name, (None,))[0] is module:
                del _verified[name]
        raise
