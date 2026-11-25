# Layout Patterns

Use the smallest pattern justified by the approved component graph.

## Single Component

```text
project/
|-- src/
|-- tests/
|-- README.md
`-- .gitignore
```

Use `scaffold-project` for new repositories or components, including a single
language. For Python-only creation, assign a sole root unit at `.` and call the
Python producer and readiness phase. Existing component maintenance stays with
the language specialist.

## Modular Monolith

```text
project/
|-- apps/
|   |-- backend/
|   `-- web/
|-- infra/
|   `-- terraform/
|-- deploy/
|   `-- helm/
|-- .github/
|   `-- workflows/
|-- README.md
`-- .gitignore
```

API and background worker capabilities may share `apps/backend` while retaining
separate runtime units.

## Multi-Component Repository

```text
project/
|-- apps/
|-- libraries/
|-- infra/
|-- deploy/
|-- docs/
|-- .github/
|-- README.md
`-- .gitignore
```

Use this only when the approved design contains independently owned source or
deployment units. Do not turn every technology or external dependency into a
top-level directory.

## Path Naming

- Keep display name, directory name, distribution/package name, import/module
  name, and workspace name as separate explicit fields.
- Prefer stable component nouns such as `backend`, `web`, `worker`, or `cli`
  only when they reflect approved boundaries.
- Do not create empty directories; Git does not preserve them.
- Do not create root `LICENSE`, `CHANGELOG.md`, Makefile, or editor configuration
  unless the approved lifecycle requires them.

## Python-Only Root

Use one Python materialization unit at `.` for ordinary root pyproject/src
layout. It may coexist with independent `frontend/`, `deployment/` or other
disjoint nested units. Do not move an approved package into an artificial apps
directory merely to fit the coordinator. Nested units exclusively own their
subtrees and cannot enter `src/`, `tests/`, `scripts/`, `.venv/`, `build/`,
`dist/`, `.ruff_cache/`, `.pytest_cache/` or `htmlcov/`.

Physical containment does not imply shared dependencies or runtime authority.
Keep separate locks/environments for independently installed Python components;
this support does not create a uv workspace. The Python producer constrains and
checks both source and wheel distribution membership.

The [Python packaging guide](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/)
explains import isolation through src layout. [uv's workspace guidance](https://docs.astral.sh/uv/concepts/projects/workspaces/)
recommends independent projects when separate environments are required.
[Vite](https://vite.dev/guide/) gives the frontend its own project root. These
are supported packaging choices, not evidence that one layout is universally best.
