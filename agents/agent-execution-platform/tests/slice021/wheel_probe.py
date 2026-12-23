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

CURRENT_SMOKE_SHA256 = "1e4e06477932d09a65b6f4207176bd4e77e892ef0dc7a68b7cd3340a7872b8a7"
HISTORICAL_SMOKE_SHA256 = "3f7dd5fec65f4b4785088d2c3bb11781635cf2a7be562022eb748105fb0c76e1"
SDK_SOURCE_MEMBERS = {"scripts/agent_runtime_proof.py", "src/_aep_build.py", "uv.lock"}
MIGRATIONS = (
    "data/application-migrations.json",
    "data/knowledge-migrations.json",
    "data/memory-migrations.json",
)


def current_archive_owner(copy):
    baseline = copy / "tests/slice021/previous-smoke.txt"
    current = copy / "scripts/smoke-wheel.py"
    for path, expected, label in (
        (baseline, HISTORICAL_SMOKE_SHA256, "Historical smoke baseline changed"),
        (current, CURRENT_SMOKE_SHA256, "Accepted current smoke owner changed"),
    ):
        assert path.is_file() and not path.is_symlink(), label
        assert digest(path.read_bytes()) == expected, label
    old_tree, new_tree = ast.parse(baseline.read_text()), ast.parse(current.read_text())

    def verify_body(tree):
        return next(
            ast.parse(node.value.value).body
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "VERIFY" for target in node.targets
            )
        )

    old_verify, new_verify = verify_body(old_tree), verify_body(new_tree)
    assert ast.dump(ast.Module(body=new_verify[: len(old_verify)], type_ignores=[])) == ast.dump(
        ast.Module(body=old_verify, type_ignores=[])
    ), "Original installed-consumer checks changed"
    old_functions = {node.name: node for node in old_tree.body if isinstance(node, ast.FunctionDef)}
    new_functions = {node.name: node for node in new_tree.body if isinstance(node, ast.FunctionDef)}
    # Extend the historical AST by the one reviewed Markdown clause. The
    # separate archive check below binds its exact inventory and every byte.
    predicate = old_functions["package_member"].body[0].value
    assert isinstance(predicate, ast.BoolOp) and isinstance(predicate.op, ast.And)
    _, alternatives = predicate.values
    assert isinstance(alternatives, ast.BoolOp) and isinstance(alternatives.op, ast.Or)
    alternatives.values.append(
        ast.parse(
            'path.as_posix().startswith(SUPPORT_INSTRUCTIONS) and path.suffix == ".md"',
            mode="eval",
        ).body
    )
    for name in ("package_member", "run"):
        assert ast.dump(new_functions[name]) == ast.dump(old_functions[name]), (
            "Original package predicate or command owner changed"
        )

    def source_members(function):
        sets = [node for node in ast.walk(function) if isinstance(node, ast.Set)]
        assert len(sets) == 1
        values = sets[0].elts
        assert all(
            isinstance(value, ast.Constant) and isinstance(value.value, str) for value in values
        )
        assert len(values) == len({value.value for value in values})
        return sets[0]

    old_source = old_functions["verify_source_archive"]
    new_source = new_functions["verify_source_archive"]
    old_members, new_members = source_members(old_source), source_members(new_source)
    assert {value.value for value in new_members.elts} == {
        value.value for value in old_members.elts
    } | SDK_SOURCE_MEMBERS, "Unreviewed source archive members"
    # Only the exact three accepted SDK source entries differ. Every original
    # path, file-type and undeclared-member rejection statement stays exact.
    new_members.elts = old_members.elts
    assert ast.dump(new_source) == ast.dump(old_source), (
        "Original source archive predicates changed"
    )

    def wheel_members(function):
        blocks = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.With)
            and any(
                isinstance(item.context_expr, ast.Call)
                and isinstance(item.context_expr.func, ast.Name)
                and item.context_expr.func.id == "ZipFile"
                for item in node.items
            )
        ]
        assert len(blocks) == 1
        return blocks[0]

    assert ast.dump(wheel_members(new_functions["main"])) == ast.dump(
        wheel_members(old_functions["main"])
    ), "Original wheel member predicates changed"
    owner = runpy.run_path(str(current), run_name="s21_reviewed_archive_owner")
    assert owner["RUNTIME_LOCK"] == "data/agent-runtime.uv.lock"
    assert owner["SUPPORT_INSTRUCTIONS"] == "data/support-agent-skills/skills/"
    assert owner["RESOURCE_SCHEMA"] == "schemas/resource-control-v1.schema.json"
    assert tuple(name for name in owner["RESOURCES"] if name in RESOURCES) == RESOURCES
    assert tuple(owner["RESOURCES"]) == (
        owner["RUNTIME_LOCK"],
        *MIGRATIONS,
        "data/human-access.json",
        "data/current-human-access.json",
        "data/mandatory-duty-policy.json",
        "data/agent-templates.json",
        "data/capabilities.json",
        "data/support-agent-skills/catalog.json",
        "data/schemas/capabilities.schema.json",
        "data/schemas/domain.schema.json",
        "data/schemas/resource-control-v1.schema.json",
        "data/schemas/role-catalog.schema.json",
        "data/schemas/model-credential-approvals.schema.json",
        "data/schemas/model-catalog-approvals.schema.json",
    )
    return owner


def resource_bytes(owner, source, wheel, copy):
    schema = owner["verify_resource_schema_archives"](source, wheel, copy)
    resource_name = "data/" + owner["RESOURCE_SCHEMA"]
    permissions = owner["permission_source_bytes"](copy)
    owner["verify_permission_archives"](source, wheel, permissions)
    catalogs = owner["catalog_source_bytes"](copy)
    owner["verify_catalog_archives"](source, wheel, catalogs)
    instructions = owner["support_instruction_source_bytes"](copy)
    owner["verify_support_instruction_archives"](source, wheel, instructions)
    # The migration uses the historical permission file. Only the separately
    # named current projection may match the current human-access contract.
    expected = {f"data/{name}": data for name, data in (permissions | catalogs).items()}
    expected.update(
        {f"data/support-agent-skills/{name}": data for name, data in instructions.items()}
    )
    for name in MIGRATIONS:
        expected[name] = (copy / "src/ai_support" / name).read_bytes()
    for name in owner["RESOURCES"]:
        if name not in (owner["RUNTIME_LOCK"], resource_name) and name not in expected:
            expected[name] = (copy / "docs/contracts" / name.removeprefix("data/")).read_bytes()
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
    hashes = {name: digest(data) for name, data in expected.items()}
    hashes[resource_name] = schema[owner["RESOURCE_SCHEMA"]]["source_sha256"]
    return hashes, metadata["Version"]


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
        owner = current_archive_owner(copy)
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
        lock_identity = owner["verify_lock_archives"](
            source, wheel, (copy / "uv.lock").read_bytes()
        )
        private_write(evidence / "runtime-lock-archives.json", stable(lock_identity))
        resources, version = resource_bytes(owner, source, wheel, copy)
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
                    "wheel": "prebuilt archive supplied at build-result boundary; accepted current main and unchanged original wheel predicates",
                    "sdist": "accepted current verify_source_archive with original predicates and exact SDK source additions",
                    "source_owner_sha256": CURRENT_SMOKE_SHA256,
                    "historical_smoke_sha256": HISTORICAL_SMOKE_SHA256,
                    "historical_predicates": "original VERIFY prefix, three SDK source additions and one exact support Markdown clause with separate inventory checks",
                    "raw_lock": lock_identity,
                }
            ),
        )
        native_result(evidence, indices, {vectors[i]["id"]: True for i in indices})


if __name__ == "__main__":
    main()
