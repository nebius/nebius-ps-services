"""Owned fixture I/O for the frozen S21 driver, never product authority."""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT / "tests/slice021"
SETUP = PROJECT / "build/slice021-setup"
RESOURCES = (
    "data/human-access.json",
    "data/agent-templates.json",
    "data/schemas/capabilities.schema.json",
    "data/schemas/domain.schema.json",
    "data/schemas/role-catalog.schema.json",
)
PYTHON_BUILD_OUTPUTS = (
    "build/",
    "src/agent_execution_platform.egg-info/",
    "src/ai_support/_version.py",
)
FRONTEND_BUILD_OUTPUTS = (
    "frontend/node_modules/",
    "frontend/tools/openapi/node_modules/",
    "frontend/dist/",
)
CURRENT_BUILD_SOURCES = {
    "pyproject.toml": "e720c954cd22ba9bfeac66529ac3ee263e9aabc9ffde11781d7967b58b52c622",
    "uv.lock": "685a12a4978846f8c3d6d80428652a971ff2bfe72619c4765e686dabe1b17c55",
}


def stable(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(name):
    return json.loads((FIXTURES / name).read_bytes())


def corpus():
    data = (FIXTURES / "corpus.json").read_bytes()
    assert digest(data) == "44d26badca0bc48ac72de496c1385e0b6a76419eba942b76c843e7346b0dd2e0"
    return json.loads(data)


def frozen_contract(name, original_name):
    data = (FIXTURES / name).read_bytes()
    # Public test-data projections retain the exact frozen commands and wheels.
    # Historical source bindings and all seven build-wheel identities stay exact.
    # current_build_sources separately checks the reviewed current composition.
    # Private workflow status, timestamps and planning history stay outside Git.
    projected = {
        "native-check-commands-candidate-0005.json": "2ece00c8d793e7932e873edd1c52788ff1bbb2a76967c8f487baa603f8960d21",
        "build-dependencies-candidate-0001.json": "7ff798d979e80b59766bf969710cd73a9bc9886555349eeed2356abd667b5f06",
    }
    assert digest(data) == projected[original_name]
    return json.loads(data)


def current_build_sources(root):
    """Compose reviewed current inputs with the unchanged historical wheel contract."""
    historical = frozen_contract(
        "build-dependencies.json", "build-dependencies-candidate-0001.json"
    )
    assert {historical[key]["path"] for key in ("source_lock", "source_pyproject")} == set(
        CURRENT_BUILD_SOURCES
    )
    for relative, expected in CURRENT_BUILD_SOURCES.items():
        path = root / relative
        assert path.is_file() and not path.is_symlink(), "Current build input type changed"
        assert stat.S_IMODE(path.stat().st_mode) == 0o644, "Current build input mode changed"
        assert digest(path.read_bytes()) == expected, "Current build input bytes changed"
    return dict(CURRENT_BUILD_SOURCES)


def environment(*, source=True):
    env = {
        key: value for key, value in os.environ.items() if key in {"PATH", "LANG", "LC_ALL", "TZ"}
    }
    env.update(PYTHONDONTWRITEBYTECODE="1", UV_OFFLINE="1", GIT_OPTIONAL_LOCKS="0")
    if source:
        env["PYTHONPATH"] = str(PROJECT / "src")
    return env


def private_write(path, data):
    with path.open("xb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(data)


def evidence_root(label):
    base = PROJECT / "build/slice021"
    safe_directory(base)
    result = base / f"{label}-{uuid.uuid4().hex}"
    result.mkdir(mode=0o700)
    return result


def safe_directory(path):
    assert path.is_absolute() and path.is_relative_to(PROJECT)
    current = PROJECT
    for part in path.relative_to(PROJECT).parts:
        current = current / part
        if current.exists() or current.is_symlink():
            assert not current.is_symlink() and current.is_dir()
        else:
            current.mkdir(mode=0o700)
    assert current.resolve() == path


def command(argv, *, cwd, evidence, label, env=None, expected=0, guard=None):
    assert isinstance(argv, list) and all(isinstance(item, str) for item in argv)
    assert Path(cwd).is_dir()
    if guard is not None:
        verify_copy(*guard)
    before = time.monotonic()
    stdout, stderr = evidence / f"{label}.stdout", evidence / f"{label}.stderr"
    with stdout.open("xb") as out, stderr.open("xb") as err:
        os.fchmod(out.fileno(), 0o600)
        os.fchmod(err.fileno(), 0o600)
        result = subprocess.run(
            argv,
            cwd=cwd,
            env=environment() if env is None else env,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            umask=0o022,
            check=False,
        )
    row = dict(
        argv=argv,
        cwd=str(cwd),
        exit_code=result.returncode,
        elapsed_seconds=time.monotonic() - before,
        stdout_sha256=digest(stdout.read_bytes()),
        stderr_sha256=digest(stderr.read_bytes()),
    )
    private_write(evidence / f"{label}.json", stable(row))
    if guard is not None:
        verify_copy(*guard)
    print(
        json.dumps(
            {
                "stage": label,
                "exit_code": result.returncode,
                "elapsed_seconds": row["elapsed_seconds"],
            }
        ),
        flush=True,
    )
    if expected is not None and result.returncode != expected:
        # Preserve original diagnostics in private files. This process returns
        # the real failed command code; no reinterpretation as expected RED.
        raise subprocess.CalledProcessError(result.returncode, argv)
    return row, stdout, stderr


def inventory(root=PROJECT):
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."],
        cwd=root,
        env=environment(source=False),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
    )
    names = [os.fsdecode(item) for item in result.stdout.split(b"\0") if item]
    assert len(names) == len(set(names)) and names
    facts = {}
    for name in sorted(names):
        relative = Path(name)
        assert not relative.is_absolute() and ".." not in relative.parts
        path = root / relative
        st = path.lstat()
        assert stat.S_ISREG(st.st_mode) and not path.is_symlink(), name
        assert path.resolve().is_relative_to(root.resolve()), name
        facts[name] = {"sha256": digest(path.read_bytes()), "mode": stat.S_IMODE(st.st_mode)}
    index_result = subprocess.run(
        ["git", "rev-parse", "--git-path", "index"],
        cwd=root,
        env=environment(source=False),
        capture_output=True,
        check=True,
    )
    index = Path(os.fsdecode(index_result.stdout).strip())
    if not index.is_absolute():
        index = root / index
    return {"files": facts, "index_sha256": digest(index.read_bytes())}


def assert_inventory(frozen, root=PROJECT):
    assert inventory(root) == frozen, "Candidate source or index changed"


def facts(root, names):
    result = {}
    for name in names:
        path = root / name
        st = path.lstat()
        assert stat.S_ISREG(st.st_mode) and not path.is_symlink()
        result[name] = {"sha256": digest(path.read_bytes()), "mode": stat.S_IMODE(st.st_mode)}
    return result


def verify_copy(root, inputs, outputs=(), mutable=()):
    """Preserve every input and reject additions outside exact output locations."""
    assert root.is_dir() and not root.is_symlink()
    allowed = tuple(Path(name.rstrip("/")) for name in outputs)
    assert all(not name.is_absolute() and ".." not in name.parts for name in allowed)

    def output(name):
        return any(
            name == path or (str(raw).endswith("/") and name.is_relative_to(path))
            for raw, path in zip(outputs, allowed, strict=True)
        )

    present = []
    for directory, dirs, files in os.walk(root):
        parent = Path(directory)
        kept = []
        for name in dirs:
            path = parent / name
            assert not path.is_symlink(), "Escaping or substituted copy directory"
            if not output(path.relative_to(root)):
                kept.append(name)
        dirs[:] = kept
        for name in files:
            path = parent / name
            relative = path.relative_to(root)
            assert not path.is_symlink() and path.is_file()
            if not output(relative):
                present.append(str(relative))
    expected = {name for name in inputs if not output(Path(name))}
    assert set(present) == expected, "Undeclared added or removed copy input"
    preserved = {name: value for name, value in inputs.items() if name not in mutable}
    assert facts(root, preserved) == preserved, "Copied input changed"


@contextmanager
def owned_tree(label, evidence):
    temporary_root = Path(tempfile.gettempdir()).resolve()
    target = Path(tempfile.mkdtemp(prefix=f"aep-s21-{label}-", dir=temporary_root)).resolve()
    assert target.parent == temporary_root and target.name.startswith("aep-s21-")
    os.chmod(target, 0o700)
    private_write(evidence / f"{label}-tree.json", stable({"path": str(target)}))
    success = False
    try:
        yield target
        success = True
    finally:
        # Failed copies and safe diagnostics remain available to the evaluator.
        # Only this exact freshly-created temporary descendant is ever removed.
        if success:
            assert (
                target.parent == temporary_root
                and target.name.startswith("aep-s21-")
                and not target.is_symlink()
            )
            shutil.rmtree(target)
            assert not target.exists(), "Owned fixture cleanup failed"


@contextmanager
def exact_copy(label, evidence, mutable_outputs=(), outputs=()):
    before = inventory()
    with owned_tree(label, evidence) as target:
        private_write(
            evidence / f"{label}-copy.json", stable({"path": str(target), "input": before})
        )
        for name, info in before["files"].items():
            source = PROJECT / name
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(source.read_bytes())
                os.fchmod(stream.fileno(), info["mode"])
        assert facts(target, before["files"]) == before["files"]
        assert_inventory(before)
        yield target, before["files"]
        verify_copy(target, before["files"], (*outputs, *mutable_outputs), mutable_outputs)
        assert_inventory(before)


def npm_setup(copy, evidence):
    roots = ("frontend", "frontend/tools/openapi")
    names = tuple(
        path.relative_to(copy).as_posix()
        for path in copy.rglob("*")
        if path.is_file() and "node_modules" not in path.relative_to(copy).parts
    )
    inputs = facts(copy, names)
    outputs = tuple(f"{root}/node_modules/" for root in roots)
    for root in roots:
        generator_root = root == "frontend/tools/openapi"
        argv = ["npm", "ci", "--offline", "--no-audit", "--no-fund"]
        if not generator_root:
            argv.append("--include=dev")
        command(
            argv,
            cwd=copy / root,
            evidence=evidence,
            label="generator-dependencies" if generator_root else "frontend-dependencies",
            env=environment(source=False),
            guard=(copy, inputs, outputs),
        )


def verify_wheelhouse(wheelhouse):
    contract = frozen_contract("build-dependencies.json", "build-dependencies-candidate-0001.json")
    assert wheelhouse.is_dir() and not wheelhouse.is_symlink()
    assert {p.name for p in wheelhouse.iterdir()} == {row["filename"] for row in contract["wheels"]}
    for row in contract["wheels"]:
        path = wheelhouse / row["filename"]
        assert path.is_file() and not path.is_symlink()
        data = path.read_bytes()
        assert len(data) == row["size"] and digest(data) == row["sha256"]
    return contract


def build_environment(cache):
    wheelhouse = SETUP / "wheels"
    contract = verify_wheelhouse(wheelhouse)
    constraints = SETUP / "build-constraints.txt"
    expected = "".join(f"{row['name']}=={row['version']}\n" for row in contract["wheels"])
    assert constraints.read_text() == expected
    cache.mkdir(mode=0o700)
    env = environment(source=False)
    env.update(
        PIP_CONFIG_FILE=os.devnull,
        PIP_NO_INDEX="1",
        PIP_FIND_LINKS=str(wheelhouse),
        PIP_CONSTRAINT=str(constraints),
        PIP_ONLY_BINARY=":all:",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PIP_CACHE_DIR=str(cache),
    )
    return env


def native_result(evidence, indices, predicates):
    values = corpus()["vectors"]
    assert set(predicates) == {values[i]["id"] for i in indices}
    assert all(value is True for value in predicates.values())
    private_write(
        evidence / "native-results.json",
        stable({"kind": "executed_native_assertions", "results": predicates}),
    )
    print(
        json.dumps({"native_results": predicates, "evidence": str(evidence)}, sort_keys=True),
        flush=True,
    )
