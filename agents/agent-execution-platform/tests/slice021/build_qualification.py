"""Setup-only build closure and offline controls; no product acceptance."""

import json
import os
import shutil
import sys
import tarfile
from pathlib import Path

import build
from build.env import DefaultIsolatedEnv
from common import (
    PYTHON_BUILD_OUTPUTS,
    SETUP,
    command,
    evidence_root,
    exact_copy,
    facts,
    private_write,
    stable,
    verify_copy,
    verify_wheelhouse,
)
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def named_requirements(requirements, versions):
    result = set()
    for text in requirements:
        requirement = Requirement(text)
        assert requirement.url is None and not requirement.extras
        if requirement.marker is not None and not requirement.marker.evaluate():
            continue
        name = canonicalize_name(requirement.name)
        assert name in versions and versions[name] in requirement.specifier
        result.add(name)
    return result


def build_one(source, distribution, output, versions, rows):
    with DefaultIsolatedEnv(installer="pip") as isolated:
        builder = build.ProjectBuilder.from_isolated_env(isolated, source)
        names = named_requirements(builder.build_system_requires, versions)
        isolated.install(builder.build_system_requires)
        dynamic = builder.get_requires_for_build(distribution)
        names |= named_requirements(dynamic, versions)
        isolated.install(dynamic)
        actual = isolated.installed_versions(set(versions))
        assert names <= set(actual)
        assert all(version == versions[name] for name, version in actual.items())
        artifact = Path(builder.build(distribution, output))
        rows.append(
            {
                "distribution": distribution,
                "static": sorted(builder.build_system_requires),
                "dynamic": sorted(dynamic),
                "installed": actual,
            }
        )
    assert not Path(isolated.path).exists(), "Build isolation cleanup failed"
    return artifact


def safe_extract(source, destination):
    destination.mkdir(mode=0o700)
    with tarfile.open(source) as archive:
        members = archive.getmembers()
        assert members and len(members) <= 50000
        assert sum(member.size for member in members) <= 512 * 1024 * 1024
        roots = set()
        for member in members:
            path = Path(member.name)
            assert not path.is_absolute() and ".." not in path.parts
            assert member.isfile() or member.isdir()
            roots.add(path.parts[0])
        assert len(roots) == 1
        archive.extractall(destination, filter="data")
    return destination / roots.pop()


def missing_wheel_diagnostic(diagnostics, name, version):
    """Recognize an unavailable exact pin, not an arbitrary resolver failure."""
    requested = f"{name}=={version}"
    lines = [line.strip() for line in diagnostics.splitlines()]
    if f"ERROR: No matching distribution found for {requested}" in lines:
        return True
    # With the frozen constraint file pip 26.3 reports ResolutionImpossible,
    # even when the request and constraint agree and only the wheel is absent.
    unavailable = (
        "Additionally, some packages in these conflicts have no matching distributions "
        f"available for your environment:\n{name}\n"
    )
    return (
        f"The user requested {requested}" in lines
        and f"The user requested (constraint) {requested}" in lines
        and (
            f"ERROR: Cannot install {requested} because these package versions "
            "have conflicting dependencies."
        )
        in lines
        and any(line.startswith("ERROR: ResolutionImpossible:") for line in lines)
        and unavailable in "\n".join(lines) + "\n"
    )


def main():
    evidence = evidence_root("build-qualification")
    contract = verify_wheelhouse(SETUP / "wheels")
    versions = {canonicalize_name(row["name"]): row["version"] for row in contract["wheels"]}
    for key in ("PIP_NO_INDEX", "PIP_FIND_LINKS", "PIP_CONSTRAINT", "PIP_CONFIG_FILE"):
        assert key in os.environ
    assert os.environ["PIP_NO_INDEX"] == "1" and os.environ["PIP_CONFIG_FILE"] == os.devnull
    assert Path(os.environ["PIP_FIND_LINKS"]).resolve() == (SETUP / "wheels").resolve()
    rows = []
    with exact_copy("build-qualification", evidence, outputs=PYTHON_BUILD_OUTPUTS) as (
        copy,
        inputs,
    ):
        temporary = copy.parent / f"{copy.name}-controls"
        temporary.mkdir(mode=0o700)
        successful = False
        try:
            source = build_one(copy, "sdist", temporary / "api-dist", versions, rows)
            verify_copy(copy, inputs, PYTHON_BUILD_OUTPUTS)
            extracted = safe_extract(source, temporary / "extracted")
            extracted_inputs = facts(
                extracted,
                [
                    str(path.relative_to(extracted))
                    for path in extracted.rglob("*")
                    if path.is_file()
                ],
            )
            verify_copy(extracted, extracted_inputs, PYTHON_BUILD_OUTPUTS)
            build_one(extracted, "wheel", temporary / "api-dist", versions, rows)
            verify_copy(extracted, extracted_inputs, PYTHON_BUILD_OUTPUTS)
            verify_copy(copy, inputs, PYTHON_BUILD_OUTPUTS)
            # Also exercise the unchanged actual command flow used by smoke:
            # default build creates sdist and builds its extracted wheel.
            command(
                [sys.executable, "-m", "build", "--outdir", str(temporary / "cli-dist")],
                cwd=copy,
                evidence=evidence,
                label="original-build-cli",
                env=dict(os.environ),
                guard=(copy, inputs, PYTHON_BUILD_OUTPUTS),
            )
            assert len(list((temporary / "cli-dist").glob("*.tar.gz"))) == 1
            assert len(list((temporary / "cli-dist").glob("*.whl"))) == 1
            missing = temporary / "missing-wheel"
            shutil.copytree(SETUP / "wheels", missing)
            removed = next(row for row in contract["wheels"] if row["name"] == "setuptools")
            (missing / removed["filename"]).unlink()
            negative_env = dict(os.environ)
            negative_env["PIP_FIND_LINKS"] = str(missing)
            with DefaultIsolatedEnv(installer="pip") as isolated:
                result, stdout, stderr = command(
                    [
                        sys.executable,
                        "-m",
                        "pip",
                        "--python",
                        isolated.python_executable,
                        "install",
                        "--no-deps",
                        "--no-input",
                        f"setuptools=={removed['version']}",
                    ],
                    cwd=temporary,
                    evidence=evidence,
                    label="missing-wheel-refusal",
                    env=negative_env,
                    expected=None,
                )
                assert result["exit_code"] == 1
                diagnostics = stdout.read_text() + "\n" + stderr.read_text()
                assert missing_wheel_diagnostic(diagnostics, removed["name"], removed["version"]), (
                    "Installer did not report the exact missing wheel"
                )
                assert isolated.installed_versions({removed["name"]}) == {}, (
                    "Missing distribution installed despite refusal"
                )
            assert not Path(isolated.path).exists()
            tampered = temporary / "tampered-wheel"
            shutil.copytree(SETUP / "wheels", tampered)
            target = tampered / contract["wheels"][0]["filename"]
            data = target.read_bytes()
            target.write_bytes(bytes([data[0] ^ 1]) + data[1:])
            try:
                verify_wheelhouse(tampered)
            except AssertionError:
                pass
            else:
                raise AssertionError("Tampered wheel admitted before installer")
            private_write(
                evidence / "qualification.json",
                stable(
                    {
                        "scope": "setup-only; no product credit",
                        "builds": rows,
                        "original_cli": True,
                        "missing_wheel_no_index_refusal": True,
                        "tampered_before_installer": True,
                    }
                ),
            )
            successful = True
        finally:
            if successful:
                assert (
                    temporary.parent == copy.parent
                    and temporary.name == f"{copy.name}-controls"
                    and not temporary.is_symlink()
                )
                shutil.rmtree(temporary)
                assert not temporary.exists()
    print(
        json.dumps(
            {"setup_build_qualification": "passed", "evidence": str(evidence)}, sort_keys=True
        )
    )


if __name__ == "__main__":
    main()
