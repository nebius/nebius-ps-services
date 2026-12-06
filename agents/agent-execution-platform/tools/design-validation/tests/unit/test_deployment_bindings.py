"""First-party executing-code and selected-input guards; no validation-result mocks as proof."""

import hashlib
import importlib.metadata
from pathlib import Path

import aep_deployment
import aep_deployment.plan as owner
import pytest

import aep_design_validation.cli as cli
from aep_design_validation.snapshot import InvalidInput, Snapshot
from aep_design_validation.validation import Validator

DEPENDENCY = "deployment/src/aep_deployment/"
CLOSURE = ("__init__.py", "plan.py")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    files = {
        "docs/contracts/openapi.json": b'{"openapi":"3.1.0","info":{"title":"Synthetic binding","version":"1"},"paths":{}}',
        "docs/contracts/schemas/domain.schema.json": b"{}",
        "docs/design.md": b"synthetic design\n",
        "docs/requirements.md": b"synthetic requirements\n",
        DEPENDENCY + "__init__.py": Path(aep_deployment.__file__).read_bytes(),
        DEPENDENCY + "plan.py": Path(owner.__file__).read_bytes(),
    }
    package = Path(cli.__file__).parent
    for path in package.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".json"} and path.name != "_version.py":
            files[
                "tools/design-validation/src/aep_design_validation/"
                + path.relative_to(package).as_posix()
            ] = path.read_bytes()
    files["tools/design-validation/uv.lock"] = (
        Path(__file__).resolve().parents[2] / "uv.lock"
    ).read_bytes()
    for name, raw in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return root


@pytest.mark.parametrize("member", CLOSURE)
def test_snapshot_captures_dependency_and_rejects_midrun_source_drift(project, member):
    snapshot = Snapshot(project)
    path = project / DEPENDENCY / member
    assert (
        snapshot.hashes().get(DEPENDENCY + member) == hashlib.sha256(path.read_bytes()).hexdigest()
    )
    path.write_bytes(path.read_bytes() + b"\n# changed after capture\n")
    with pytest.raises(InvalidInput, match="changed"):
        snapshot.unchanged()


@pytest.mark.parametrize("member", CLOSURE)
def test_cli_rejects_selected_dependency_mismatch_before_predicates(
    project, member, monkeypatch, capsys
):
    path = project / DEPENDENCY / member
    path.write_bytes(
        path.read_bytes() + b"\n# same distribution version, different selected owner\n"
    )
    called = []

    def suite(_self):
        called.append(True)
        return {"status": "pass", "counts": {}, "errors": []}

    monkeypatch.setattr(Validator, "run", suite)
    assert cli.main(["--project-root", str(project)]) == 1
    assert not called
    assert "Executing validator differs" in capsys.readouterr().out


@pytest.mark.parametrize("member", CLOSURE)
def test_cli_cannot_overwrite_dependency_input_with_report(project, member, monkeypatch):
    target = project / DEPENDENCY / member
    original = target.read_bytes()
    monkeypatch.setattr(Validator, "run", lambda _: {"status": "pass", "counts": {}, "errors": []})
    assert cli.main(["--project-root", str(project), "--json-output", str(target)]) == 1
    assert target.read_bytes() == original


def test_required_deployment_distribution_is_not_an_optional_dev_group(project, monkeypatch):
    actual = importlib.metadata.version

    def version(name):
        if name == "aep-deployment":
            raise importlib.metadata.PackageNotFoundError(name)
        return actual(name)

    monkeypatch.setattr(importlib.metadata, "version", version)
    validator = Validator(Snapshot(project))
    validator.structures()
    assert "Required validator dependency absent: aep-deployment" in validator.errors


def test_matching_cli_reaches_predicates_and_snapshot_excludes_unrelated_deployment(
    project, monkeypatch
):
    (project / "deployment/unrelated.txt").write_text("not a validator input")
    snapshot = Snapshot(project)
    assert {name for name in snapshot.data if name.startswith("deployment/")} == {
        DEPENDENCY + name for name in CLOSURE
    }
    called = []

    def suite(_self):
        called.append(True)
        return {"status": "pass", "counts": {}, "errors": []}

    monkeypatch.setattr(Validator, "run", suite)
    assert cli.main(["--project-root", str(project)]) == 0
    assert called == [True]


@pytest.mark.parametrize("mutation", ["missing", "symlink", "parent-symlink"])
def test_dependency_inputs_cannot_be_missing_or_symlinked(project, tmp_path, mutation):
    path = project / DEPENDENCY / "plan.py"
    raw = path.read_bytes()
    if mutation == "missing":
        path.unlink()
    elif mutation == "symlink":
        path.unlink()
        outside = tmp_path / "outside.py"
        outside.write_bytes(raw)
        path.symlink_to(outside)
    else:
        directory = path.parent
        moved = project / "other-package"
        directory.rename(moved)
        directory.symlink_to(moved, target_is_directory=True)
    with pytest.raises(InvalidInput, match="Missing|Symlink"):
        Snapshot(project)


@pytest.mark.parametrize(
    "source", [{"editable": "../../deployment"}, {"directory": "../../foreign"}]
)
def test_deployment_lock_source_must_be_the_noneditable_selected_sibling(project, source):
    snapshot = Snapshot(project)
    name = "tools/design-validation/uv.lock"
    old = 'source = { directory = "../../deployment" }'
    replacement = (
        "source = { " + ", ".join(f'{key} = "{value}"' for key, value in source.items()) + " }"
    )
    assert old in snapshot.data[name].decode()
    snapshot.data[name] = snapshot.data[name].decode().replace(old, replacement, 1).encode()
    validator = Validator(snapshot)
    validator.structures()
    assert (
        "Required first-party deployment source differs from selected sibling" in validator.errors
    )


@pytest.mark.parametrize("mutation", ["none", "missing", "stale"])
def test_tooling_provenance_requires_exact_deployment_code_rows(project, mutation):
    snapshot = Snapshot(project)
    hashes = snapshot.hashes()
    tooling = {
        name: digest
        for name, digest in hashes.items()
        if name.startswith(("tools/design-validation/", "deployment/"))
    }
    provenance = {
        "files": [
            {"active": name.removeprefix("docs/"), "active_sha256": digest}
            for name, digest in hashes.items()
            if name.startswith("docs/contracts/")
        ],
        "alignment_additions": [],
        "tooling": {
            "files": [
                {"project_relative": name, "sha256": digest} for name, digest in tooling.items()
            ]
        },
        "canonical_pair": {
            name: hashes[name] for name in ("docs/design.md", "docs/requirements.md")
        },
    }
    if mutation == "missing":
        provenance["tooling"]["files"] = [
            row
            for row in provenance["tooling"]["files"]
            if row["project_relative"] != DEPENDENCY + "plan.py"
        ]
    elif mutation == "stale":
        next(
            row
            for row in provenance["tooling"]["files"]
            if row["project_relative"] == DEPENDENCY + "plan.py"
        )["sha256"] = "0" * 64
    snapshot.json["docs/reports/design-closure-2026-11-25/provenance.json"] = provenance
    validator = Validator(snapshot)
    validator.provenance()
    assert bool(validator.errors) == (mutation != "none")
    assert all("tooling provenance" in error for error in validator.errors)
