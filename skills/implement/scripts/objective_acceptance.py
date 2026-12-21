"""Publish independent criterion checks for the integrated candidate."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    path = Path(__file__).resolve().parents[1] / "assets/hooks/objective_acceptance.py"
    spec = importlib.util.spec_from_file_location("implement_acceptance_contract", path)
    owner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(owner)
    import checkpoint
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("agent-home", "project-root", "catalog", "checks"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--integration-ref", help="live integration ref when verifying from another checkout")
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument("--grant-plan-sha256", help="original local grant when the execution plan advanced")
    args = parser.parse_args()
    identity = checkpoint.git_identity(args.project_root)
    packet = {"schema": "implement/acceptance-v1", "plan_sha256": args.plan_sha256,
              "scope": identity["scope"], "candidate": args.candidate,
              "catalog": checkpoint.safe_read(args.catalog).decode(),
              "checks": json.loads(checkpoint.safe_read(args.checks))}
    if args.grant_plan_sha256:
        packet["grant_plan_sha256"] = args.grant_plan_sha256
    catalog = owner.validate(packet)
    root = Path(subprocess.check_output(["git", "-C", str(args.project_root), "rev-parse", "--show-toplevel"],
                                        text=True, timeout=10).strip())
    git = ["git", "-C", str(root)]
    ref = args.integration_ref
    if ref is None:
        symbolic = subprocess.run([*git, "symbolic-ref", "--quiet", "HEAD"], capture_output=True, text=True, timeout=5)
        if symbolic.returncode == 0:
            ref = symbolic.stdout.strip()
        else:
            paths = subprocess.check_output([*git, "rev-parse", "--path-format=absolute", "--git-common-dir", "--git-dir"],
                                            text=True, timeout=5).splitlines()
            admin = Path(paths[1]).relative_to(paths[0])
            ref = "main-worktree/HEAD" if admin == Path(".") else admin.as_posix() + "/HEAD"
    if owner.current_integration(root, ref, args.candidate):
        packet["integration_ref"] = ref
    elif args.integration_ref:
        raise ValueError("integration ref differs from the verified candidate")
    owner.check_candidate(root, packet, catalog)
    raw = json.dumps(packet, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    owner.require(len(raw) <= checkpoint.LIMIT, "acceptance receipt exceeds checkpoint limit")
    key = owner.sha(raw)
    directory = checkpoint.bucket(args.agent_home, identity, True)
    path = directory / ("implement-acceptance-" + key + ".json")
    with checkpoint.locked(directory):
        if not path.exists():
            fd, name = tempfile.mkstemp(dir=directory)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(name, path)
                checkpoint.sync_directory(directory)
            finally:
                Path(name).unlink(missing_ok=True)
        owner.require(checkpoint.safe_read(path) == raw, "acceptance publication changed")
    print(json.dumps({"sha256": key, "path": str(path), "verified": len(catalog["criteria"]),
                      "objective_contract_sha256": owner.scope_digest(catalog["objective_sha256"], catalog["scope"])}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from None
