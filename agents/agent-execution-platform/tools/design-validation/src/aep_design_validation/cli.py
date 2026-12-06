"""Stable command-line and evidence-output contract."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

from .snapshot import DEPLOYMENT_MODULES, InvalidInput, Snapshot
from .validation import Validator


def verify_executing_code(snapshot):
    """Bind both first-party code owners to the selected immutable input bytes."""
    package = Path(__file__).parent
    for path in package.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".json"} and path.name != "_version.py":
            name = (
                "tools/design-validation/src/aep_design_validation/"
                + path.relative_to(package).as_posix()
            )
            if snapshot.data.get(name) != path.read_bytes():
                raise InvalidInput("Executing validator differs from selected project: " + name)
    for name, module in DEPLOYMENT_MODULES.items():
        if snapshot.data.get(name) != Path(module.__file__).read_bytes():
            raise InvalidInput("Executing validator differs from selected project: " + name)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Validate AEP design inputs offline; never execute runtime acceptance."
    )
    parser.add_argument(
        "--project-root", required=True, type=Path, help="AEP project containing docs/contracts"
    )
    parser.add_argument(
        "--json-output",
        type=Path,
        help="Write deterministic evidence outside validated input folders",
    )
    args = parser.parse_args(argv)
    output = args.json_output.resolve() if args.json_output else None
    project = args.project_root.resolve()
    if output and (
        any(
            output.is_relative_to(project / folder)
            for folder in ("docs", "tools/design-validation")
        )
        or any(output == (project / name).resolve() for name in DEPLOYMENT_MODULES)
    ):
        print("Design validation failed: JSON output must be outside validated input folders")
        return 1
    try:
        snapshot = Snapshot(args.project_root)
        verify_executing_code(snapshot)
        report = Validator(snapshot).run()
        exit_code = 0 if report["status"] == "pass" else 1
    except (InvalidInput, ValueError, KeyError, TypeError) as exc:
        report = {
            "status": "fail",
            "counts": {},
            "errors": [str(exc)],
            "evidence_boundary": "Validation did not complete; no passing evidence.",
        }
        exit_code = 1
    except OSError as exc:
        report = {
            "status": "fail",
            "counts": {},
            "errors": ["Input unavailable: " + str(exc)],
            "evidence_boundary": "Validation did not complete; no passing evidence.",
        }
        exit_code = 2
    if output:
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix=".design-validation-", dir=output.parent)
            try:
                with os.fdopen(fd, "w") as stream:
                    json.dump(report, stream, indent=2, sort_keys=True)
                    stream.write("\n")
                os.replace(temporary, output)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        except OSError as exc:
            print("Design validation output unavailable: " + str(exc))
            return 2
    print(
        f"Design validation: {report['status'].upper()} — {report['counts'].get('assertions', 0)} assertions; {len(report['errors'])} failures"
    )
    for error in report["errors"][:20]:
        print("  " + error)
    print("Runtime acceptance and quality evaluations: not-run.")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
