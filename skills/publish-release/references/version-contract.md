# Optional project version preparation

Projects opt in with `.release-version.json` at the selected project root.
The release skill remains language-neutral: each project owns its metadata
formats and versioning method. No configuration means no adapter runs. Public
flags and version selection are unchanged; never infer a new version bump.

```json
{
  "schema_version": 1,
  "command": ["python3", "scripts/release-version.py"],
  "metadata_files": ["src/example/_version.py", "plugin.json"]
}
```

The command is an argument array, not shell text. The runner appends
`prepare|check --version X.Y.Z --tag <normalized-tag>`, uses the selected project
directory and a 60-second timeout. Nonzero exit or timeout blocks continuation;
raw adapter output is suppressed. Filenames and Python are examples, not required
conventions. Shell, Node, Rust and other projects can supply their own commands.

`prepare` must be deterministic and idempotent and change only declared existing
metadata files. `check` must be read-only and reject version/tag disagreements.
Both finish synchronously without background jobs, network publication, commits,
staging, tags or pushes. Paths cannot escape the project, traverse symlinks or
hard links, or address Git internals. The runner compares nonignored repository
content, declared metadata, index and refs before/after execution. This is a
reviewed-code contract, not a sandbox: ignored unrelated files and external
effects are not isolated by these checks.

SCM projects may check companion metadata before tagging while retaining tagged
runtime/artifact checks. Do not compare a pre-tag SCM development version with
the release version. Static projects may prepare explicit metadata or a canonical
constant. Non-Python projects retain their own artifact/digest verification.

## Owner sequence

Validate the optional contract during setup before opening a release checkpoint.
Open records its identity, including absence. Serialized session preparation
first runs shell preflight/changelog preparation, then adapter `prepare` and
`check`. Live enrollment, branch and tag checks precede adapter mutation.
Failures may leave partly prepared content: inspect and retry idempotently;
never reset user work or publish an incomplete preparation.

If a broken declaration must be corrected before a PR is bound, retain the
checkpoint and fix it through the release owner's normal preparation. Explicitly
call private `reconcile-version --project-dir <project> --tag <tag>
--expected-contract <previous-sha256-or-absent>`. It requires the same unbound
branch, exact prior identity and successful live preflight, records the old/new
contracts, then prepares/checks again. It preserves reservations and deadlines.
Normal prepare/resume never performs this adoption automatically.

Bind checks the actual reviewed execution and committed contract. Ordinary resume
cannot adopt added, removed or changed configuration. Old checkpoints without
an adapter field remain usable only when relevant source also has no contract.
Legitimate repairs use existing guarded review reconciliation, retaining old/new
contract identities. Exact merged source must agree with the selected contract.

Before initial tagging and every resumed push, call this private owner action:

```text
python3 <skill>/scripts/release_session.py check-version \
  --project-dir <source-project> --tag <tag> --checkout <isolated-clone-root>
```

It verifies the clean isolated exact merged checkout and runs only `check`.
Tag recording/restoration repeat it before their effects. Self-contained shell
primitives and copied templates do not independently discover/enforce adapters;
the canonical session orchestrator owns these checks.

## Workflow and enrolled boundaries

Delegate release YAML setup to github-workflows. For an opted-in ordinary project,
generate an explicit project-owned `check` step using the tag-derived version
before building/publishing artifacts. Retain artifact metadata/digest checks.
Never rewrite source metadata after merge/tag, install this skill into CI, or
introduce a privileged generic command-dispatch workflow.

Enrolled repositories retain the shared Actions coordinator and reserved version.
No local adapter preparation, changelog rollover or tag path runs there.
Equivalent preparation requires a separately scoped coordinator contract;
an opt-in file never grants a local publication fallback.
