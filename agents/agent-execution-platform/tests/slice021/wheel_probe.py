"""Actual sdist/wheel/install proof plus original-owner archive negatives."""

import ast
import io
import runpy
import shutil
import sys
import tarfile
import tomllib
from contextlib import contextmanager
from email.parser import Parser
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from zipfile import ZipFile

from common import (
    PROJECT,
    PYTHON_BUILD_OUTPUTS,
    RESOURCES,
    build_environment,
    command,
    corpus,
    digest,
    evidence_root,
    exact_copy,
    facts,
    native_result,
    owned_tree,
    private_write,
    stable,
)


def unchanged_archive_owner(copy):
    baseline = (copy / "tests/slice021/previous-smoke.txt").read_text()
    baseline_verify = next(
        ast.parse(node.value.value).body
        for node in ast.parse(baseline).body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "VERIFY" for target in node.targets)
    )

    def shape(data):
        tree = ast.parse(data)
        for node in tree.body:
            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == "RESOURCES"
            ):
                node.value = ast.Constant(value="DECLARED_RESOURCE_INVENTORY")
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "VERIFY" for target in node.targets
            ):
                # New installed-consumer assertions may follow the original
                # probe, but cannot replace or modify any original statement.
                probe = ast.parse(node.value.value).body
                assert ast.dump(
                    ast.Module(body=probe[: len(baseline_verify)], type_ignores=[])
                ) == ast.dump(ast.Module(body=baseline_verify, type_ignores=[])), (
                    "Original installed-consumer checks changed"
                )
                node.value = ast.Constant(value="APPENDED_CONSUMER_CHECKS")
        return ast.dump(tree, include_attributes=False)

    current = copy / "scripts/smoke-wheel.py"
    assert shape(current.read_text()) == shape(baseline)
    owner = runpy.run_path(str(current), run_name="s21_original_archive_owner")
    assert tuple(owner["RESOURCES"]) == RESOURCES
    return owner


def resource_bytes(source, wheel, copy):
    expected = {
        name: (copy / "docs/contracts" / name.removeprefix("data/")).read_bytes()
        for name in RESOURCES
    }
    with tarfile.open(source) as archive:
        for resource, data in expected.items():
            members = [
                member for member in archive if member.name.endswith(f"/src/ai_support/{resource}")
            ]
            assert len(members) == 1 and members[0].isfile()
            with archive.extractfile(members[0]) as stream:
                assert stream.read() == data
    with ZipFile(wheel) as archive:
        for resource, data in expected.items():
            assert archive.namelist().count(f"ai_support/{resource}") == 1
            assert archive.read(f"ai_support/{resource}") == data
        names = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        assert len(names) == 1
        metadata = Parser().parsestr(archive.read(names[0]).decode())
    return {name: digest(data) for name, data in expected.items()}, metadata["Version"]


def original_negatives(owner, source, wheel, fixture, distribution):
    unexpected = "ai_support/data/s21-undeclared.json"
    bad_source = fixture / "undeclared.tar.gz"
    with tarfile.open(source) as original, tarfile.open(bad_source, "w:gz") as changed:
        members = original.getmembers()
        root = PurePosixPath(members[0].name).parts[0]
        for member in members:
            if member.isfile():
                with original.extractfile(member) as stream:
                    changed.addfile(member, stream)
            else:
                assert member.isdir()
                changed.addfile(member)
        extra = tarfile.TarInfo(f"{root}/src/{unexpected}")
        extra.size, extra.mode = 2, 0o644
        changed.addfile(extra, io.BytesIO(b"{}"))
    try:
        owner["verify_source_archive"](bad_source, distribution)
    except RuntimeError as error:
        assert str(error) == f"Unexpected source archive member: src/{unexpected}"
    else:
        raise AssertionError("Original source-archive owner accepted extra resource")
    bad_wheel = fixture / wheel.name
    shutil.copyfile(wheel, bad_wheel)
    with ZipFile(bad_wheel, "a") as archive:
        archive.writestr(unexpected, b"{}")
    supplied = fixture / "supplied-archive"
    supplied.mkdir(mode=0o700)

    @contextmanager
    def supplied_temporary(*, prefix):
        assert prefix == "wheel-smoke-"
        yield str(supplied)

    calls = []

    def supply_built_archives(argv, *, cwd, env):
        # Explicit negative-fixture seam: supply a separately built valid
        # sdist and mutated wheel at the original build-result boundary. This
        # is never reported as a successful build or installed-consumer proof.
        assert not calls and argv[:3] == [sys.executable, "-m", "build"]
        assert argv[3:] == ["--outdir", str(supplied / "dist")]
        assert Path(cwd).resolve() == Path(owner["__file__"]).resolve().parents[1]
        assert env["PIP_NO_INDEX"] == "1"
        (supplied / "dist").mkdir()
        shutil.copyfile(source, supplied / "dist" / source.name)
        shutil.copyfile(bad_wheel, supplied / "dist" / bad_wheel.name)
        calls.append(argv)

    globals_ = owner["main"].__globals__
    original_run, original_tempfile, original_argv = globals_["run"], globals_["tempfile"], sys.argv
    try:
        globals_["run"] = supply_built_archives
        globals_["tempfile"] = SimpleNamespace(TemporaryDirectory=supplied_temporary)
        sys.argv = [str(owner["__file__"])]
        try:
            owner["main"]()
        except RuntimeError as error:
            assert str(error) == f"Undeclared package resource: {unexpected}"
            assert len(calls) == 1
        else:
            raise AssertionError("Original wheel owner accepted extra resource")
    finally:
        globals_["run"], globals_["tempfile"], sys.argv = (
            original_run,
            original_tempfile,
            original_argv,
        )


def main():
    evidence = evidence_root("installed-artifact")
    with (
        exact_copy("installed-artifact", evidence, outputs=PYTHON_BUILD_OUTPUTS) as (copy, inputs),
        owned_tree("installed-consumer", evidence) as fixture,
    ):
        env = build_environment(fixture / "pip-cache")
        owner = unchanged_archive_owner(copy)
        command(
            [str(PROJECT / ".venv/bin/python"), "-m", "build", "--outdir", str(fixture / "dist")],
            cwd=copy,
            evidence=evidence,
            label="actual-sdist-and-wheel",
            env=env,
            guard=(copy, inputs, PYTHON_BUILD_OUTPUTS),
        )
        sources, wheels = (
            list((fixture / "dist").glob("*.tar.gz")),
            list((fixture / "dist").glob("*.whl")),
        )
        assert len(sources) == len(wheels) == 1
        source, wheel = sources[0], wheels[0]
        distribution = tomllib.loads((copy / "pyproject.toml").read_text())["project"]["name"]
        owner["verify_source_archive"](source, distribution)
        resources, version = resource_bytes(source, wheel, copy)
        environment = fixture / "environment"
        env["UV_PROJECT_ENVIRONMENT"] = str(environment)
        command(
            ["uv", "sync", "--locked", "--no-install-project", "--no-default-groups"],
            cwd=copy,
            evidence=evidence,
            label="isolated-runtime-dependencies",
            env=env,
            guard=(copy, inputs, PYTHON_BUILD_OUTPUTS),
        )
        python = environment / "bin/python"
        command(
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(python),
                "--no-deps",
                "--no-index",
                str(wheel),
            ],
            cwd=fixture,
            evidence=evidence,
            label="install-exact-wheel",
            env=env,
            guard=(copy, inputs, PYTHON_BUILD_OUTPUTS),
        )
        for name in ("corpus.json", "catalog.json", "binding.py", "installed_probe.py"):
            private_write(fixture / name, (copy / "tests/slice021" / name).read_bytes())
        payload = {
            "distribution": distribution,
            "version": version,
            "resources": resources,
            "fixture_root": str(fixture),
            "source_roots": [str(PROJECT), str(copy)],
            "corpus": str(fixture / "corpus.json"),
            "catalog": str(fixture / "catalog.json"),
            "binding_fixture": str(fixture / "binding.py"),
        }
        private_write(fixture / "payload.json", stable(payload))
        command(
            [
                str(python),
                "-I",
                "-B",
                str(fixture / "installed_probe.py"),
                str(fixture / "payload.json"),
            ],
            cwd=fixture,
            evidence=evidence,
            label="actual-installed-consumer",
            env=env,
            guard=(copy, inputs, PYTHON_BUILD_OUTPUTS),
        )
        # The negative owner's existing environment copying observes this
        # explicitly bounded fixture environment; restore this process after it.
        import os

        original_environment = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(env)
            original_negatives(owner, source, wheel, fixture, distribution)
            assert facts(copy, inputs) == inputs
        finally:
            os.environ.clear()
            os.environ.update(original_environment)
        vectors = corpus()["vectors"]
        indices = (281, 284, 285)
        private_write(
            evidence / "archive-negative-boundary.json",
            stable(
                {
                    "wheel": "prebuilt archive supplied at build-result boundary; original main/predicate unmodified",
                    "sdist": "actual original verify_source_archive",
                    "source_owner_ast": "unchanged except declared RESOURCES",
                }
            ),
        )
        native_result(evidence, indices, {vectors[i]["id"]: True for i in indices})


if __name__ == "__main__":
    main()
