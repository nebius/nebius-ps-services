#!/usr/bin/env python3
"""Installer-owned bundle packaging; never mutate global installed helpers."""
import argparse
import json
from pathlib import Path

from workflow_state import WorkflowError, _load_skill_support, lock
from workflow_support_workspace import load, authenticates, authenticate_revision, authorize, require
from workflow_runtime import build
from worktree_interop import InteropError, commit_repository_lock


def package(run_dir, operation, session, *, hq_generation=None):
    from agent_runtime import agent_home
    from workflow_deferred_writers import repair_quiescence
    from workflow_runtime import adoption_pending, binding, identity_catalog, source_provenance
    with lock(run_dir.parent):
        value = load(run_dir, operation)
        def authority():
            return authorize(run_dir, session, hq_generation=hq_generation,
                             operation=operation, files=value["allocation"]["files"])
        _, objective = authority()
        if hq_generation is None:
            repair_quiescence(run_dir)
        with commit_repository_lock(Path(value["source_root"])):
            value = authenticate_revision(value)
            require(objective["revisions"][-1]["sha256"] == value["objective_sha256"],
                    "repair objective changed before packaging")
            catalog = Path(value["checkout"]) / value["catalog_scope"]
            original = Path(value["source_root"]) / value["catalog_scope"]
            skills = {Path(name).relative_to(value["catalog_scope"]).parts[0] for name in value["allocation"]["files"]}
            for name in skills:
                if (catalog / name / "SKILL.md").exists():
                    authenticates(original / name, catalog / name)
            if hq_generation is not None and adoption_pending(run_dir):
                # Packaging is source-only. A retained missing pin stays missing
                # until the coordinator's separate reviewed adoption operation.
                logical = Path(value["bootstrap_identity_catalog"])
                provenance = source_provenance(logical)
                require(provenance == value["bootstrap_provenance"] and Path(provenance["catalog"]) == original,
                        "retained packaging source differs from installed provenance")
            else:
                logical = identity_catalog(Path(binding(run_dir)["catalog"]))
            result = build(catalog, agent_home(), identity_catalog=logical,
                           reviewed_source={"commit": value["reviewed_head"], "result_sha256": value["result_sha256"],
                                            "repository": value["common"], "scope": value["catalog_scope"]})
            _, current = authority()
            require(current["revisions"][-1]["sha256"] == value["objective_sha256"],
                    "repair objective changed during packaging")
            if hq_generation is None:
                repair_quiescence(run_dir)
            authenticate_revision(value)
            return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--operation", required=True)
    parser.add_argument("--hq-generation", type=int)
    args = parser.parse_args()
    try:
        _load_skill_support("runtime", __file__, "worktree/scripts/workflow_runtime_install.py")
        from agent_runtime import native_session_id
        result = package(args.run_dir, args.operation, native_session_id(), hq_generation=args.hq_generation)
        print(json.dumps({"status": "PACKAGED", "bundle": result, "activation": "NOT_OBSERVED"}))
        return 0
    except (WorkflowError, InteropError, OSError, ValueError) as error:
        print(json.dumps({"status": "BLOCKED", "code": getattr(error, "code", "INSTALLER_INVALID")}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
