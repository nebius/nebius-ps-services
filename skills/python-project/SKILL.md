---
name: python-project
description: "Own Python candidates and readiness for scaffold-project creation; directly maintain Python packaging, dependencies, tests, and tooling with uv, src layout, Ruff, and pytest. Preserve an existing package manager unless uv migration is requested; route domain infrastructure elsewhere."
---

# Python Project

## Help

For `$python-project --help` or `$python-project -h` (including native Claude forms), return concise help and stop before
any workflow step. State the purpose and invocation policy. Show exact usage
for every public action. Describe each public action, positional
argument, and flag in one concise line, including `-h, --help`; say "No
additional public flags" when there are no others. Use only the documented
public interface. For internal or coordinator-only skills, state that boundary
and that no standalone public workflow action exists. After the selected
`SKILL.md` is loaded, help is report-only: do not call any additional tools,
inspect project state, or modify files, private state, Git, or external systems.
Never expose private helper actions or flags or treat help as workflow
authorization.

## Agent Compatibility

Use `$python-project` in Codex, `/python-project` in Claude Code, or
`/skills:python-project` in the Claude plugin. Dollar-prefixed skill examples
refer to the same named skill on either host; use the native invocation syntax.
Preserve the declared invocation policy, approvals and workflow ownership.
Use available native tools; an unavailable required capability is a blocker,
never permission to bypass a guard or claim unobserved behavior.

## Purpose

Scaffold production-grade Python repositories with conservative, uv-first
defaults and one authoritative dependency workflow.

## Invocation Scope

Check scope before routing so specialist calls cannot recurse:

- Creation entry: a request to create a Python project/component hands repository
  coordination to scaffold-project once, including explicit $python-project
  creation requests. Do not maintain a second standalone creation writer.
- standalone: directly maintain an existing Python project, including dependency
  changes, tests, packaging, tooling and building an existing wheel.
- coordinated-candidate: generate only assigned private candidates through
  scripts/python_project.py; never write the target or invoke the coordinator.
- bootstrap: after guarded apply, resolve dependencies and verify the owned
  project environment. This phase never re-enters creation routing.

Creation normally finishes ready to develop under the original user request;
no separate execute phrase or dependency-setup permission is required. Honor
plan-only, files-only, offline and actual host restrictions.

Read references/project-contract.md for the closed producer contract. Core
executable profiles are package/library, CLI, API and systemd. Extended UI,
IaC, security/networking and AI/ML references remain specialist guidance; do
not claim their executable generation is supported or silently omit them.

Root README and Makefile belong to scaffold-project, root ignore rules to
gitignore, and root CI to github-workflows. Supply integration requirements
and Python command recommendations to those owners. Assigned component-local
README/Makefile remain Python-owned. Never generate, template, or hand-edit
uv.lock in a candidate bundle: dependency resolution is a post-integration step
of the same authorized creation workflow. It is produced by uv during bootstrap.

## Use This Skill For

- Creating a new Python project from scratch.
- Standardizing an existing Python repo layout and tooling.
- Adding or improving:
  - CLI applications
  - systemd services/timers
  - API services and UI apps
  - IaC and automation integration
  - security and networking controls
  - AI/ML pipelines and model-serving structure

## Defaults

- Use one canonical uv project workflow for new scaffolds. Existing projects
  retain their current package manager unless the user requests migration; an
  authorized migration removes dual install and lock authorities unless the
  user explicitly requires them.
- `pyproject.toml` with PEP 621 metadata.
- `pyproject.toml` declares supported Python, direct dependencies, development
  groups, consumer extras, and approved sources. Keep profile dependencies out
  of the scaffold until their profile is selected.
- Generate `uv.lock` with uv, commit and review it, and never hand-edit or
  template it. Treat requirements files as derived exports for external
  consumers, not a second source of truth.
- Prefer `pyproject.toml` as the single packaging metadata source. Add a minimal
  `setup.py` compatibility shim only when the user explicitly requests it for a
  named existing build or release entrypoint.
- `setuptools` + `setuptools-scm` for build/versioning.
- `src/` package layout.
- If the package exposes `__version__`, a runtime resolver that prefers live
  SCM state in source checkouts and falls back to metadata/generated version
  files for installed artifacts.
- `ruff` for linting/formatting checks.
- `pytest` for tests.
- Purpose-based test layout:
  - `tests/unit/` for focused behavior with isolated external boundaries.
  - `tests/integration/` for real component collaboration and controlled dependencies.
  - Optional `tests/contract/` for interface compatibility and `tests/e2e/` for workflows.
  - `tests/conftest.py` for small shared fixtures and selection/network guardrails.
  - Regression belongs in the lowest reproducing layer; smoke is a critical subset.
- `Typer` + `Rich` for CLI UX.
- `Pydantic` for config/schema validation.
- `Makefile` with `.DEFAULT_GOAL := all` and aggregate `all` target (for example `all: check build`).
- CI pattern:
  - Pull requests: lint, fast unit/integration/offline-contract tests, installed-wheel smoke.
  - Default-branch/release/manual runs: full non-external tests and branch coverage.
  - External tests: separate explicit manual environment lane with target preflight.
- Optional packaged systemd assets in `src/<package>/systemd/`.

## Workflow

1. For creation, hand orchestration to scaffold-project; inside candidate or
   bootstrap scope stay with that bounded phase. For direct maintenance, inspect
   existing files and preserve the package manager. Gather missing essentials only:
   - Project name (distribution) and import package name.
   - Project kind: deployable application or published library.
   - Existing package manager and lock authority, plus whether migration to uv
     is explicitly requested.
   - Python version range (default: `>=3.11,<3.14`).
   - Workload profile(s): `cli`, `systemd`, `api`, `ui`, `iac`, `automation`, `security`, `networking`, `ai-ml`.
   - When `systemd` is selected, the fully qualified service module. Generate
     that importable module under `src/`; do not assume an `agent.main` path.
   - Runtime target (local VM, container, Kubernetes, hybrid).
2. Start from:
   - `references/base-layout.md`
   - `references/dependency-management.md`
   - `references/testing.md`
   - `assets/pyproject.toml.template`
   - `assets/Makefile.template`
   - `assets/tests-conftest.py.template`
3. Load only relevant profile references:
   - `references/cli-systemd.md`
   - `references/api-ui.md`
   - `references/iac-automation-security-networking.md`
   - `references/ai-ml.md`
   - `references/testing.md` when adding or standardizing tests
4. In creation, use the executable producer and coordinator; in maintenance,
   report only the requested changes. Present creation output in this order:
   - Directory tree
   - Full file contents (one file at a time)
   - Exact locked bootstrap/lint/test/build/run commands
   - Dependency-resolution result or an explicit pending reason
   - Security + operations checklist
5. Keep placeholders (`TODO`) for environment-specific values and never invent secrets.

For dependency additions, removals, upgrades, migration, stale-lock failures,
or resolver conflicts, read `references/dependency-management.md` and follow
its mutation, application-versus-library, index-trust, and failure-preservation
rules. Inspect `uv self version`, concise command help, and long-form
`uv help <command>` before using version-sensitive options.

## Output Contract

For a newly created project, the coordinator assembles these artifacts; do not
add unrelated files during standalone maintenance:

- `pyproject.toml`
- `MANIFEST.in` with positive source-distribution scope and artifact checks
- For new or migrated uv projects, a committed `uv.lock` generated by uv after
  final dependency selection. If safe resolution was not run, report it as
  pending instead of synthesizing the file.
- `.gitignore`
- `README.md`
- `src/<package>/__init__.py`
- `src/<package>/__main__.py` only for a selected CLI
- `tests/conftest.py`
- `tests/unit/`
- `tests/integration/` when meaningful real collaboration exists; omit empty layers.

Add these when selected:

- `cli`: `src/<package>/cli.py` and `[project.scripts]`.
- `systemd`: an importable source module matching the selected service module,
  `src/<package>/systemd/*.service`, optional `*.timer`, and package-data
  configuration.
  - Provision the service environment with a locked uv sync and bind
    `ExecStart` to the exact project-owned `.venv` interpreter and selected
    module, never ambient Python or an assumed module path.
  - Add service arguments only when the matching parser is generated and
    tested.
- `api`: `src/<package>/api.py` (ASGI app) and production run guidance.
- `ui`: `src/<package>/ui.py` and auth/network boundary notes.
- `iac`: `infra/terraform/` (or point to `$terraform` skill for full scaffolding).
- `automation`: `Makefile`, `.github/workflows/ci.yml`, `.pre-commit-config.yaml`.
  - Root CI and Makefile are produced by their integration owners.
  - `Makefile` must set `.DEFAULT_GOAL := all`.
  - `Makefile` must include an `all` target that aggregates primary checks/build.
  - `Makefile` should expose `test-unit`, `test-integration`, and `coverage`.
  - Makefile and CI must check lock freshness, sync with `--locked`, and run
    project commands with `uv run --locked`; do not retain a parallel pip
    install path.
  - CI uses the same Makefile selections; tags never authorize external tests.
- `ai-ml`: `src/<package>/ml/` split for train/eval/infer pipelines.

In coordinated-candidate scope, limit this list to paths explicitly assigned
inside the component. Return candidate path, mode, provenance, and validation
requirements rather than writing the target.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

## Non-Negotiable Guardrails

- No secret material in repo, samples, logs, tests, or docs.
- Keep uv index credentials external to repository configuration and lockfiles.
- Keep uv's default `first-index` strategy; do not weaken index selection to
  work around a resolution failure. Use named indexes and `explicit = true`
  when an index should serve only explicitly bound packages.
- Do not use `--frozen` as the CI freshness check, use broad `--upgrade` for a
  scoped dependency request outside the isolated library lower-bound lane, or
  use `--active` against an unrelated environment by default.
- Preserve uv's resolver explanation on failure. Do not silently widen Python
  support, weaken constraints, switch indexes, or broaden the upgrade.
- Ignore runtime, build, cache, credential, and local config artifacts.
- Prefer bounded dependency ranges (`>=x,<y`) and avoid unconstrained pins unless required.
- Keep commands idempotent where practical.
- Use typed boundaries for external inputs (Pydantic models/dataclasses).
- Return explicit non-zero exit codes for CLI failures.
- Avoid shelling out when a Python API exists; if shell is required, set explicit timeouts and sanitize args.
- Keep networking code timeout-safe and retry-safe.
- Unit tests must not access the network, real cloud APIs, or external infrastructure.
- Test observable behavior at the lowest meaningful layer; add a reproducing
  regression for behavior-changing bug fixes and explain missing failing-first proof.
- Mock external boundaries, not internal call graphs; prefer `tmp_path` for file IO.
- Keep fixtures small, explicit and function-scoped unless isolation is proven.
- Require pytest-socket; layer markers never grant networking. External tests
  require opt-in and target preflight. Read `references/testing.md` for limits.
- Treat flakes as defects; do not default to reruns. Keep branch coverage without
  arbitrary thresholds and add xdist only for measured benefit.
- Route public standalone React/TypeScript/Vite source to `frontend-project`
  and container artifacts to `container`.

## Versioning and Release Pattern

Default to `setuptools-scm` with SemVer tags:

- Tag format: `<project>-vMAJOR.MINOR.PATCH`
- If the package exports `__version__`, do not import the generated
  `_version.py` file directly from `__init__.py` for source/editable checkouts.
  Prefer a `runtime_version.py` helper that tries live SCM state first, then
  package metadata, then the generated version file.
- Generated runtime version file: `src/<package>/_version.py`
- Do not manually edit the version in `pyproject.toml` when SCM versioning is enabled.

For containerized/Helm-delivered apps, keep version layers related but independent:

- App version (source of functional behavior):
  - SemVer from tags.
- Image version (source of deployed artifact):
  - publish immutable tags (`sha-<shortsha>`, and release tags like `X.Y.Z` + `X.Y.Z-g<shortsha>`).
  - prefer production deploys pinned by digest.
- Helm chart versioning:
  - `Chart.yaml.version` tracks chart packaging changes.
  - `Chart.yaml.appVersion` tracks the default app/image SemVer.
  - do not force chart `version` to equal app SemVer.

## Executable Producer

Read references/project-contract.md before render, validate or bootstrap.
Use `scripts/python_project.py render --request <json> --output <private-dir>`,
`validate --manifest <json>`, or
`bootstrap --target <repository> --bundle <private-bundle> --candidate-set <id>`. These are internal specialist actions;
normal user requests remain natural language.

## Templates and References

- `assets/pyproject.toml.template`: baseline project metadata and tooling.
- `assets/cli.py.template`: Typer-based CLI starter.
- `assets/api.py.template`: FastAPI starter with health endpoint.
- `assets/systemd.service.template`: hardened service unit baseline requiring
  `{{service_module}}` to match a generated importable source module.
- `assets/Makefile.template`: local developer workflow and fast test targets.
- `assets/tests-conftest.py.template`: test-layer selection and explicit network policy using pytest-socket.
- `assets/test-cli.py.template`: sample unit tests for a Typer CLI.
- `assets/smoke-wheel.py.template`: isolated installed-artifact smoke helper.
- `assets/github-actions-ci.yml.template`: CI with fast hermetic checks, artifact smoke and full non-external coverage.

Use detailed references only when needed:

- `references/base-layout.md`
- `references/dependency-management.md`
- `references/cli-systemd.md`
- `references/api-ui.md`
- `references/iac-automation-security-networking.md`
- `references/ai-ml.md`
- `references/testing.md`
