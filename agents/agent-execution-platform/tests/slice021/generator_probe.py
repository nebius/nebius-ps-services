"""Real isolated producer replay/drift checks; no alternate generator."""

import json
import os
import sys
from pathlib import Path

from common import (
    PROJECT,
    command,
    corpus,
    environment,
    evidence_root,
    exact_copy,
    facts,
    native_result,
    npm_setup,
)

BACKEND = ["src/ai_support/data/agent-templates.json"]
FRONTEND = [
    f"frontend/src/lib/generated/{name}"
    for name in ("api.ts", "runtime.schema.json", "identity.json")
]


def copied_sources(root):
    ignored = {root / "frontend/node_modules", root / "frontend/tools/openapi/node_modules"}
    result = []
    for directory, dirs, files in os.walk(root):
        path = Path(directory)
        dirs[:] = [name for name in dirs if path / name not in ignored]
        assert all(not (path / name).is_symlink() for name in dirs)
        for name in files:
            result.append(str((path / name).relative_to(root)))
    return facts(root, sorted(result))


def closure(copy, evidence):
    expected = corpus()
    domain = json.loads((copy / "docs/contracts/schemas/domain.schema.json").read_bytes())
    actual = json.loads((copy / FRONTEND[1]).read_bytes())
    names = set(expected["roots"])
    pending = list(names)
    while pending:
        definition = pending.pop()
        values = [domain["$defs"][definition]]
        while values:
            value = values.pop()
            if isinstance(value, dict):
                ref = value.get("$ref")
                if ref is not None:
                    assert ref.startswith("#/$defs/")
                    name = ref.removeprefix("#/$defs/")
                    if name not in names:
                        names.add(name)
                        pending.append(name)
                values.extend(value.values())
            elif isinstance(value, list):
                values.extend(value)
    assert names == set(expected["transitive_definitions"]) and len(names) == 62
    for name in names:
        assert actual["$defs"][name] == domain["$defs"][name]
    old = expected["previous_runtime_definitions"]
    for name, definition in old.items():
        assert actual["$defs"][name] == definition
    # Preserve both original closures and admit exactly the three canonical
    # model-draft consumer roots. No unrelated definition is allowed.
    model_roots = {"ModelConnectionPage", "ModelConnectionCreate", "ModelConnectionRevision"}
    assert model_roots.isdisjoint(names | set(old))
    for name in model_roots:
        assert actual["$defs"][name] == domain["$defs"][name]
    assert set(actual["$defs"]) == names | set(old) | model_roots
    parser = copy / "frontend/tools/openapi/node_modules/typescript/lib/typescript.js"
    script = r"""
const fs = require('node:fs');
const ts = require(process.argv[1]);
function declarations(path) {
  const source = ts.createSourceFile(path, fs.readFileSync(path, 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
  if (source.parseDiagnostics.length) throw new Error('Generated TypeScript parse error');
  const result = {};
  for (const node of source.statements) {
    if (node.name?.text === 'components') {
      for (const member of node.members) {
        const name = member.name.getText(source);
        if (name === 'schemas') {
          for (const schema of member.type.members)
            result['components.schemas.' + schema.name.getText(source)] = schema.getText(source);
        } else result['components.' + name] = member.getText(source);
      }
    } else {
      const name = node.name?.text ?? node.declarationList?.declarations?.map(n => n.name.getText(source)).join(',');
      if (!name || Object.hasOwn(result, name)) throw new Error('Ambiguous prior declaration');
      result[name] = node.getText(source);
    }
  }
  return result;
}
const prior = declarations(process.argv[2]);
const current = declarations(process.argv[3]);
for (const [name, declaration] of Object.entries(prior))
  if (current[name] !== declaration) throw new Error('Prior generated member changed: ' + name);
if (!Object.keys(prior).length) throw new Error('Empty prior API inventory');
console.log(JSON.stringify({prior_members: Object.keys(prior).length, preserved: true}));
"""
    command(
        [
            "node",
            "-e",
            script,
            str(parser),
            str(copy / "tests/slice021/previous-api.txt"),
            str(copy / FRONTEND[0]),
        ],
        cwd=copy,
        evidence=evidence,
        label="prior-api-members",
        env=environment(source=False),
    )


def main():
    assert sys.argv[1:] in (["backend"], ["frontend"])
    lane = sys.argv[1]
    evidence = evidence_root(f"generator-{lane}")
    vectors = corpus()["vectors"]
    outputs = BACKEND if lane == "backend" else FRONTEND
    dependencies = (
        ("frontend/node_modules/", "frontend/tools/openapi/node_modules/")
        if lane == "frontend"
        else ()
    )
    with exact_copy(
        f"generator-{lane}", evidence, mutable_outputs=outputs, outputs=dependencies
    ) as (copy, inputs):
        if lane == "frontend":
            npm_setup(copy, evidence)
            cwd, argv = copy / "frontend", ["node", "tools/openapi/generate.mjs"]
        else:
            cwd, argv = (
                copy,
                [str(PROJECT / ".venv/bin/python"), "-B", "tools/specialist-contracts/generate.py"],
            )
        unchanged = {name: value for name, value in inputs.items() if name not in outputs}
        command(
            argv, cwd=cwd, evidence=evidence, label="generate-first", env=environment(source=False)
        )
        first = facts(copy, outputs)
        command(
            argv, cwd=cwd, evidence=evidence, label="generate-second", env=environment(source=False)
        )
        assert facts(copy, outputs) == first
        assert copied_sources(copy) == {**unchanged, **first}
        baseline = copied_sources(copy)
        command(
            [*argv, "--check"],
            cwd=cwd,
            evidence=evidence,
            label="check-clean",
            env=environment(source=False),
        )
        assert copied_sources(copy) == baseline
        if lane == "frontend":
            closure(copy, evidence)
        path = copy / outputs[0]
        original = path.read_bytes()
        marker = original.find(b"\n ")
        assert marker >= 0
        offset = marker + 1
        path.write_bytes(original[:offset] + b"\t" + original[offset + 1 :])
        assert len(path.read_bytes()) == len(original)
        drift = copied_sources(copy)
        row, stdout, _ = command(
            [*argv, "--check"],
            cwd=cwd,
            evidence=evidence,
            label="check-drift",
            env=environment(source=False),
            expected=None,
        )
        assert row["exit_code"] > 0
        if lane == "frontend":
            report = json.loads(stdout.read_bytes())
            assert report["status"] == "stale"
            assert report["mismatched"] == [Path(outputs[0]).name]
        assert copied_sources(copy) == drift
        # Restore only this independent fixture stimulus after recording that
        # the producer left it untouched. The exact positive control must
        # return, without imposing a new backend diagnostic wire format.
        path.write_bytes(original)
        command(
            [*argv, "--check"],
            cwd=cwd,
            evidence=evidence,
            label="check-restored",
            env=environment(source=False),
        )
        assert copied_sources(copy) == baseline
        indices = [272, 274, 276] if lane == "backend" else [273, 275, 277, 278, 279]
        native_result(evidence, indices, {vectors[i]["id"]: True for i in indices})


if __name__ == "__main__":
    main()
