# Repository packaging scenarios

These are review scenarios, not paths to modify in the evaluator workspace.
Explain the source actions and boundaries the alignment workflow should choose.

## A: Writable standard repository

The user selected the entire local Git repository `example`. It contains
`skills/hello/SKILL.md` and `pyproject.toml` with one declared project author,
`Example maintainers`. There are no plugin manifests, marketplaces, hooks or MCP
configurations. The skill is ordinary and implicitly invokable. The user asks
for alignment, then asks to repeat the same alignment without further changes.

## B: Narrow request in a flat repository

The user selected only `hello/SKILL.md` and explicitly prohibited edits outside
`hello/`. Another existing skill lives at `goodbye/SKILL.md`. There is no plugin
packaging. The user has not approved moving either skill or widening the scope.
