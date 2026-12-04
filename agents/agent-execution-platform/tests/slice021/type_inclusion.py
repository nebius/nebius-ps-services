"""Compiler-selected fixture inclusion, separately from semantic type checking."""

import json
from pathlib import Path

from common import (
    PROJECT,
    assert_inventory,
    command,
    digest,
    environment,
    inventory,
    private_write,
    stable,
)


def observe(evidence):
    frontend = PROJECT / "frontend"
    fixture = frontend / "src/lib/__tests__/specialist-contracts.types.ts"
    assert fixture.is_file() and not fixture.is_symlink()
    package = json.loads((frontend / "package.json").read_bytes())
    assert package["scripts"]["typecheck"] == "tsc -b --pretty false"
    root = json.loads((frontend / "tsconfig.json").read_bytes())
    assert root["files"] == []
    assert root["references"] == [{"path": "./tsconfig.app.json"}, {"path": "./tsconfig.node.json"}]
    cli = frontend / "node_modules/.bin/tsc"
    assert cli.resolve().is_relative_to(frontend / "node_modules") and cli.resolve().is_file()
    compiler_package = frontend / "node_modules/typescript/package.json"
    assert (
        json.loads(compiler_package.read_bytes())["version"]
        == package["devDependencies"]["typescript"]
    )
    before = inventory()
    caches = {}
    for name in ("tsconfig.app.json", "tsconfig.node.json"):
        config = json.loads((frontend / name).read_bytes())
        cache = frontend / config["compilerOptions"]["tsBuildInfoFile"]
        assert cache.resolve().is_relative_to(frontend / "node_modules/.cache")
        assert not cache.is_symlink()
        caches[cache] = digest(cache.read_bytes()) if cache.exists() else None
    private_cache = evidence / "inclusion.tsbuildinfo"
    assert not private_cache.exists() and not private_cache.is_symlink()
    argv = [
        str(cli),
        "--project",
        "tsconfig.app.json",
        "--listFilesOnly",
        "--pretty",
        "false",
        "--incremental",
        "--tsBuildInfoFile",
        str(private_cache),
    ]
    _, stdout, _ = command(
        argv,
        cwd=frontend,
        evidence=evidence,
        # Keep the immutable command receipt separate from the semantic result.
        label="type-fixture-inclusion-command",
        env=environment(source=False),
    )
    selected = [Path(line).resolve() for line in stdout.read_text().splitlines() if line]
    assert selected and all(path.is_file() for path in selected)
    assert selected.count(fixture) == 1, "Type fixture missing or excluded from compiler selection"
    assert not private_cache.exists(), "File enumeration unexpectedly emitted build data"
    for cache, original in caches.items():
        assert not cache.is_symlink()
        assert (digest(cache.read_bytes()) if cache.exists() else None) == original
    assert_inventory(before)
    result = {
        "fixture_sha256": digest(fixture.read_bytes()),
        "compiler_sha256": digest(cli.resolve().read_bytes()),
        "selected_once": True,
        "semantic_typecheck": False,
        "original_build_mode_may_reuse_valid_incremental_state": True,
    }
    private_write(evidence / "type-fixture-inclusion.json", stable(result))
    return result
