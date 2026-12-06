"""Explicit initial dependency preparation; acceptance only verifies it."""

import json
import sys
import urllib.request
from pathlib import Path

from common import (
    PROJECT,
    SETUP,
    assert_inventory,
    build_environment,
    command,
    current_build_sources,
    digest,
    environment,
    evidence_root,
    frozen_contract,
    inventory,
    private_write,
    safe_directory,
    stable,
    verify_wheelhouse,
)
from type_inclusion import observe as type_inclusion

LOCKS = (
    "pyproject.toml",
    "uv.lock",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/tools/openapi/package.json",
    "frontend/tools/openapi/package-lock.json",
    "tools/design-validation/pyproject.toml",
    "tools/design-validation/uv.lock",
    "frontend/tsconfig.json",
    "frontend/tsconfig.app.json",
    "frontend/tsconfig.node.json",
    "frontend/src/lib/__tests__/specialist-contracts.types.ts",
)
COMPONENT_KEYS = {
    "backend": ("backend",),
    "frontend": ("node", "npm", "frontend", "frontend-generator"),
    "design": ("design",),
}


class ExactURL(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Declared wheel URL redirected; alternate fetch refused")


def source_identity():
    return {name: digest((PROJECT / name).read_bytes()) for name in LOCKS}


def verify_python(venv, evidence, label):
    script = """
import json, pathlib, sys
assert sys.implementation.name == 'cpython' and sys.version_info[:2] == (3, 12), 'CPython 3.12 required'
assert pathlib.Path(sys.prefix).resolve() == pathlib.Path(sys.argv[1]).resolve(), 'Unexpected virtualenv prefix'
print(json.dumps({'python': sys.version, 'prefix': sys.prefix}, sort_keys=True))
"""
    command(
        [str(venv / "bin/python"), "-B", "-c", script, str(venv)],
        cwd=PROJECT,
        evidence=evidence,
        label=label,
        env=environment(source=False),
    )


def inspect_environment(lane, evidence):
    if lane in {"backend", "all"}:
        current_build_sources(PROJECT)
    result = {"sources": source_identity(), "lane": lane}
    if lane in {"backend", "all"}:
        script = r"""
import importlib.metadata as m, importlib.util, json, pathlib, re, sys, tomllib
project=pathlib.Path(sys.argv[1]); expected=json.loads(sys.argv[2])
assert sys.version_info[:2] == (3,12)
assert pathlib.Path(sys.prefix).resolve() == (project/'.venv').resolve()
lock=tomllib.loads((project/'uv.lock').read_text())
metadata=tomllib.loads((project/'pyproject.toml').read_text())['project']
def normalized_name(name):
 return re.sub(r'[-_.]+','-',name).lower()
versions={}
for row in lock['package']:
 if 'version' not in row:
  # The dynamic local root is not installed by --no-install-project.
  # It cannot supply an allowed version for any installed distribution.
  assert (row['name']==metadata['name'] and row.get('source')=={'editable':'.'}
          and 'version' in metadata.get('dynamic',[]) and 'version' not in metadata), (
      'Invalid versionless lock entry: '+row['name'])
  continue
 versions.setdefault(normalized_name(row['name']),set()).add(row['version'])
installed={}
for dist in m.distributions():
 name=normalized_name(dist.metadata['Name'])
 assert name in versions and dist.version in versions[name], name
 installed[name]=dist.version
for name,version in expected.items(): assert m.version(name)==version, name
assert importlib.util.find_spec('virtualenv') is None
sys.path.insert(0,str(project/'src'))
import ai_support, ai_support.contracts
assert pathlib.Path(ai_support.contracts.__file__).resolve()==project/'src/ai_support/contracts.py'
print(json.dumps({'python':sys.version,'prefix':sys.prefix,'dependencies':installed},sort_keys=True))
"""
        contract = verify_wheelhouse(SETUP / "wheels")
        expected = {row["name"]: row["version"] for row in contract["wheels"]}
        _, output, _ = command(
            [
                str(PROJECT / ".venv/bin/python"),
                "-B",
                "-c",
                script,
                str(PROJECT),
                json.dumps(expected),
            ],
            cwd=PROJECT,
            evidence=evidence,
            label="python-identity",
            env=environment(source=False),
        )
        result["backend"] = json.loads(output.read_bytes())
    if lane in {"frontend", "all"}:
        for name, argv, cwd in (
            ("node", ["node", "--version"], PROJECT),
            ("npm", ["npm", "--version"], PROJECT),
            ("frontend", ["npm", "ls", "--all", "--json"], PROJECT / "frontend"),
            (
                "frontend-generator",
                ["npm", "ls", "--all", "--json"],
                PROJECT / "frontend/tools/openapi",
            ),
        ):
            _, output, _ = command(
                argv,
                cwd=cwd,
                evidence=evidence,
                label=f"{name}-identity",
                env=environment(source=False),
            )
            value = output.read_bytes()
            result[name] = value.decode().strip() if name in {"node", "npm"} else json.loads(value)
    if lane == "all":
        env = environment(source=False)
        script = "import aep_design_validation,pathlib,sys,json,importlib.metadata as m; assert pathlib.Path(aep_design_validation.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1])); print(json.dumps({'python':sys.version,'prefix':sys.prefix,'dependencies':{d.metadata['Name']:d.version for d in m.distributions()}},sort_keys=True))"
        _, output, _ = command(
            [
                str(PROJECT / "tools/design-validation/.venv/bin/python"),
                "-B",
                "-c",
                script,
                str(PROJECT / "tools/design-validation/src"),
            ],
            cwd=PROJECT,
            evidence=evidence,
            label="design-validator-identity",
            env=env,
        )
        result["design"] = json.loads(output.read_bytes())
    return result


def prepare_wheels():
    contract = frozen_contract("build-dependencies.json", "build-dependencies-candidate-0001.json")
    current_build_sources(PROJECT)
    safe_directory(SETUP / "wheels")
    for row in contract["wheels"]:
        target = SETUP / "wheels" / row["filename"]
        if target.exists():
            assert not target.is_symlink() and digest(target.read_bytes()) == row["sha256"]
            continue
        request = urllib.request.Request(
            row["url"], headers={"User-Agent": "AEP-declared-fixture-setup"}
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), ExactURL())
        with opener.open(request, timeout=60) as response:
            assert response.geturl() == row["url"]
            data = response.read(row["size"] + 1)
        assert len(data) == row["size"] and digest(data) == row["sha256"]
        staging = SETUP / f".{row['filename']}.verified"
        private_write(staging, data)
        assert not target.exists()
        staging.rename(target)
    constraints = "".join(
        f"{row['name']}=={row['version']}\n" for row in contract["wheels"]
    ).encode()
    path = SETUP / "build-constraints.txt"
    if path.exists():
        assert path.read_bytes() == constraints and not path.is_symlink()
    else:
        private_write(path, constraints)
    verify_wheelhouse(SETUP / "wheels")
    return contract


def components(lane):
    return ("backend", "frontend", "design") if lane == "all" else (lane,)


def qualification_binding(stdout):
    rows = [
        json.loads(line)
        for line in stdout.read_text().splitlines()
        if line.startswith("{") and "setup_build_qualification" in line
    ]
    assert len(rows) == 1 and rows[0]["setup_build_qualification"] == "passed"
    path = Path(rows[0]["evidence"]) / "qualification.json"
    assert path.is_relative_to(PROJECT / "build/slice021") and path.resolve() == path
    assert not path.is_symlink() and path.stat().st_mode & 0o777 == 0o600
    return {"path": str(path.relative_to(PROJECT)), "sha256": digest(path.read_bytes())}


def require_qualification(binding):
    assert set(binding) == {"path", "sha256"}
    path = PROJECT / binding["path"]
    assert path.is_relative_to(PROJECT / "build/slice021") and path.resolve() == path
    assert not path.is_symlink() and path.stat().st_mode & 0o777 == 0o600
    data = path.read_bytes()
    assert digest(data) == binding["sha256"]
    value = json.loads(data)
    assert value["scope"] == "setup-only; no product credit"
    assert (
        value["original_cli"]
        is value["missing_wheel_no_index_refusal"]
        is value["tampered_before_installer"]
        is True
    )
    assert [row["distribution"] for row in value["builds"]] == ["sdist", "wheel"]


def environment_binding(component, actual, qualification):
    return {
        "schema": "s21-prepared-environment-v1",
        "component": component,
        "sources": actual["sources"],
        "identity": {key: actual[key] for key in COMPONENT_KEYS[component]},
        "build_qualification": qualification if component == "backend" else None,
    }


def verify_prepared(lane, actual):
    for component in components(lane):
        path = SETUP / f"prepared-{component}.json"
        assert not path.is_symlink() and path.stat().st_mode & 0o777 == 0o600
        saved = json.loads(path.read_bytes())
        qualification = saved["build_qualification"]
        if component == "backend":
            require_qualification(qualification)
        else:
            assert qualification is None
        assert saved == environment_binding(component, actual, qualification), (
            "Prepared identity or source lock drift"
        )


def main():
    assert (
        len(sys.argv) == 3
        and sys.argv[1] in {"prepare", "verify"}
        and sys.argv[2] in {"backend", "frontend", "all"}
    )
    mode, lane = sys.argv[1:]
    if mode == "prepare":
        assert sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12), (
            "Run preparation with an existing CPython 3.12 interpreter"
        )
    if lane in {"backend", "all"}:
        current_build_sources(PROJECT)
    evidence = evidence_root(f"setup-{mode}-{lane}")
    before = inventory()
    qualification = None
    if mode == "prepare":
        safe_directory(SETUP)
        for component in components(lane):
            path = SETUP / f"prepared-{component}.json"
            assert not path.exists() and not path.is_symlink(), (
                "Preparation already recorded; use verify"
            )
        # Initial setup may populate caches. Checks and disposable fixture
        # installs always retain offline mode and never resolve new versions.
        env = environment(source=False)
        del env["UV_OFFLINE"]
        if lane in {"backend", "all"}:
            contract = prepare_wheels()
            command(
                [
                    "uv",
                    "sync",
                    "--locked",
                    "--no-install-project",
                    "--python",
                    sys.executable,
                    "--no-python-downloads",
                ],
                cwd=PROJECT,
                evidence=evidence,
                label="project-setup",
                env=env,
            )
            verify_python(PROJECT / ".venv", evidence, "project-python-identity")
            local = build_environment(evidence / "pip-cache")
            command(
                [
                    "uv",
                    "pip",
                    "install",
                    "--python",
                    str(PROJECT / ".venv/bin/python"),
                    "--no-index",
                    "--no-deps",
                    *[str(SETUP / "wheels" / row["filename"]) for row in contract["wheels"]],
                ],
                cwd=PROJECT,
                evidence=evidence,
                label="exact-build-tools",
                env=local,
            )
            _, output, _ = command(
                [str(PROJECT / ".venv/bin/python"), "-B", "tests/slice021/build_qualification.py"],
                cwd=PROJECT,
                evidence=evidence,
                label="build-dependency-qualification",
                env=local,
            )
            qualification = qualification_binding(output)
            require_qualification(qualification)
        if lane in {"frontend", "all"}:
            for label, cwd, extra in (
                ("frontend", PROJECT / "frontend", ["--include=dev"]),
                ("generator", PROJECT / "frontend/tools/openapi", []),
            ):
                command(
                    ["npm", "ci", "--no-audit", "--no-fund", *extra],
                    cwd=cwd,
                    evidence=evidence,
                    label=f"{label}-setup",
                    env=env,
                )
            type_inclusion(evidence)
        if lane == "all":
            command(
                [
                    "uv",
                    "sync",
                    "--project",
                    "tools/design-validation",
                    "--locked",
                    "--python",
                    sys.executable,
                    "--no-python-downloads",
                ],
                cwd=PROJECT,
                evidence=evidence,
                label="design-validator-setup",
                env=env,
            )
            verify_python(
                PROJECT / "tools/design-validation/.venv",
                evidence,
                "design-validator-python-identity",
            )
    actual = inspect_environment(lane, evidence)
    assert_inventory(before)
    if mode == "prepare":
        for component in components(lane):
            private_write(
                SETUP / f"prepared-{component}.json",
                stable(environment_binding(component, actual, qualification)),
            )
    verify_prepared(lane, actual)
    private_write(evidence / "identity.json", stable(actual))
    print(
        json.dumps(
            {
                "prepared_environment": lane,
                "mode": mode,
                "identity_sha256": digest(stable(actual)),
                "evidence": str(evidence),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
