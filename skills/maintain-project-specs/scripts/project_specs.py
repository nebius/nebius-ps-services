#!/usr/bin/env python3
"""Inspect, validate, publish, and explicitly migrate canonical project specs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from project_specs_lib.contracts import (
    ProjectSpecError,
    _read_file,
    inspect_document_bytes,
    inspect_pair_bytes,
    inspect_project,
    render_document_bytes,
    validate_project,
)
from project_specs_lib.lifecycle import write_validation_receipt
from project_specs_lib.migration import migrate_project, recover_migration
from project_specs_lib.transaction import publish_spec_pair
from project_specs_lib.transaction import spec_pair_lock
from project_specs_lib.targets import resolve_target
from project_specs_lib.source_bundle import read_source


def import_design(args):
    """Render a candidate pair from reviewed bodies. Publication remains a separate CAS."""
    target = resolve_target(args.project_root)
    with spec_pair_lock(target.project, target.storage_root, shared=True):
        target.check()
        design = read_source(target.project, "docs/design.md")
        current = inspect_document_bytes("design", design)
        try:
            read_source(target.project, "docs/requirements.md")
        except FileNotFoundError:
            pass
        else:
            raise ProjectSpecError("SPEC_CONFLICT", "design-only import requires absent requirements")
        if current["managed"]:
            # A complete managed counterpart is preserved exactly.
            candidate = design
            if args.design_body:
                raise ProjectSpecError("SPEC_CONFLICT", "managed design already exists; omit the design body")
        else:
            if not args.design_body:
                raise ProjectSpecError("SPEC_REQUIRED", "unmanaged design import requires a reviewed design body")
            candidate = render_document_bytes("design", _read_file(args.design_body, "reviewed design body")[1], current=design)
        req = render_document_bytes("requirements", _read_file(args.requirements_body, "reviewed requirements")[1])
        pair = inspect_pair_bytes(req, candidate)
        target.check()
        return {"design_candidate": candidate.decode(), "requirements_candidate": req.decode(),
                "expected_design_sha256": current["file_sha256"], "expected_requirements_sha256": "absent",
                "expected_head" if target.kind == "git" else "expected_filesystem_basis":
                    target.head if target.kind == "git" else target.basis, "status": pair["status"]}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Maintain one canonical requirements/design contract per selected project."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "migrate", "recover"):
        command = subparsers.add_parser(name)
        command.add_argument("--project-root", type=Path, required=True)
    importer = subparsers.add_parser("import-design")
    importer.add_argument("--project-root", type=Path, required=True)
    importer.add_argument("--requirements-body", type=Path, required=True)
    importer.add_argument("--design-body", type=Path)
    validate_parser = subparsers.add_parser("validate")
    validate_parser.add_argument("--project-root", type=Path, required=True)
    validate_parser.add_argument("--output", type=Path)
    validate_parser.add_argument("--session-id")
    candidate_parser = subparsers.add_parser("check-candidates")
    candidate_parser.add_argument("--requirements-candidate", type=Path, required=True)
    candidate_parser.add_argument("--design-candidate", type=Path, required=True)
    publish_parser = subparsers.add_parser("publish")
    publish_parser.add_argument("--project-root", type=Path, required=True)
    publish_parser.add_argument("--requirements-candidate", type=Path, required=True)
    publish_parser.add_argument("--design-candidate", type=Path, required=True)
    basis = publish_parser.add_mutually_exclusive_group(required=True)
    basis.add_argument("--expected-head")
    basis.add_argument("--expected-filesystem-basis")
    publish_parser.add_argument("--expected-requirements-sha256", required=True)
    publish_parser.add_argument("--expected-design-sha256", required=True)
    publish_parser.add_argument("--operation-id", required=True)
    publish_parser.add_argument("--expected-objective-sha256")
    publish_parser.add_argument("--expected-basis-sha256")
    return parser


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "check-candidates":
            from project_specs_lib.candidates import check_pair
            output = check_pair(_read_file(args.requirements_candidate, "requirements candidate")[0],
                                _read_file(args.design_candidate, "design candidate")[0])
        elif args.command == "import-design":
            output = import_design(args)
        elif args.command == "inspect":
            output = inspect_project(args.project_root, require_tracked=False)
        elif args.command == "validate":
            output = (
                write_validation_receipt(
                    args.project_root,
                    args.output,
                    args.session_id,
                )
                if args.output is not None
                else validate_project(args.project_root)
            )
        elif args.command == "migrate":
            output = migrate_project(args.project_root)
        elif args.command == "publish":
            requirements, _requirements_text = _read_file(
                args.requirements_candidate, "requirements candidate"
            )
            design, _design_text = _read_file(
                args.design_candidate, "design candidate"
            )
            output = publish_spec_pair(
                args.project_root,
                requirements_candidate=requirements,
                design_candidate=design,
                expected_git_head=args.expected_head,
                expected_filesystem_basis=args.expected_filesystem_basis,
                expected_requirements_sha256=args.expected_requirements_sha256,
                expected_design_sha256=args.expected_design_sha256,
                operation_id=args.operation_id,
                expected_objective_sha256=args.expected_objective_sha256,
                expected_basis_sha256=args.expected_basis_sha256,
            )
        else:
            output = recover_migration(args.project_root)
    except (ProjectSpecError, OSError) as error:
        code = (
            error.code if isinstance(error, ProjectSpecError) else "ENVIRONMENT_BLOCKER"
        )
        message = error.message if isinstance(error, ProjectSpecError) else str(error)
        status = "advisory" if args.command in {"inspect", "validate"} else "blocked"
        print(json.dumps({"status": status, "code": code, "error": message}, sort_keys=True))
        return 0 if status == "advisory" else 2
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
