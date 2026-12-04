# Specialist foundation test fixture

This fixture tests the declared specialist catalog, wire shapes, binding
selection, generated contract closure and distributable package. It does not
admit an agent, grant delegation, invoke a provider, or qualify a live runtime.
Synthetic nested graphs carry test provenance only; a valid graph does not
establish permission for onward delegation.

## Entry points

Run commands from the project root with an existing CPython 3.12 interpreter.
Initial dependency preparation is explicit:

```sh
python -B tests/slice021/setup.py prepare all
python -B tests/slice021/setup.py verify all
```

Preparation validates the outer CPython 3.12 interpreter before provisioning.
Both backend and design-validator `uv sync` commands explicitly select that
executable and disable Python downloads. Each newly prepared virtualenv must
immediately report CPython 3.12 and its exact expected prefix before setup
continues. The final comprehensive environment identity checks still apply.
The backend lock reader accepts a missing version only for the local project
whose name matches `pyproject.toml`, whose source is exactly `editable = "."`,
and whose version is declared dynamic without a static version. Setup uses
`--no-install-project`, so this root entry supplies no allowed installed version.
Every installed distribution must still match a versioned lock entry, and the
seven build tools must match their exact declared versions. Any other versionless
record fails, including an uninstalled dependency; verification never fills in or
rewrites lock versions.

Installed-distribution inventory runs before adding the source tree to the import
path. Generated source `egg-info` is therefore not mistaken for an installed
local package; an actual installed local distribution is still rejected.
The source binding includes the committed Unix-socket pytest option. That
amendment changes neither `uv.lock` nor any of the seven build-wheel identities.

Locked and installed distribution names use the same
[PyPA name normalization](https://packaging.python.org/en/latest/specifications/name-normalization/):
lowercase names and collapse each run of dots, underscores and hyphens to one
hyphen. For example, installed `boolean.py==5.0` matches locked `boolean-py==5.0`;
a different version or an unlocked distribution still fails. This comparison
does not relax the exact identity and source requirements for a versionless root.

Initial locked `uv sync` and `npm ci` provisioning may fetch dependencies and
populate caches from the existing Python and npm locks. Separately, the isolated
build qualification uses exactly seven declared build wheels, fetched only from
their exact public lock URLs. Preparation verifies their bytes, sizes, source
locks and versions, qualifies that build closure, and records private environment
bindings. Qualification retains no-index missing-wheel refusal and tamper refusal
before installation. The seven-wheel restriction applies to this build closure,
not to all initial backend, frontend, generator or design-validator dependencies.
Preparation refuses an existing preparation record. Verification installs nothing and
rejects missing qualification, changed sources or changed prepared identities.
Use `all` for a fresh combined checkout, including its separate design-validator
environment. Individual `backend` and `frontend` modes serve their respective
task checkouts; they do not establish the other lane's preparation.

The acceptance entry points preserve the original native commands:

```sh
python -B tests/slice021/check.py backend
python -B tests/slice021/check.py frontend
python -B tests/slice021/check.py combined
python -B tests/slice021/check.py complete
```

The driver first verifies setup, then performs real framework collection. It
requires exactly 272 Python and 168 frontend framework vectors, with no missing,
duplicate, extra or skipped cases. Six separately enumerated native assertions
per lane cover generator, type and artifact boundaries. Complete coverage is
286 unique vectors and 453 lane-specific results including documentation.
An absent implementation is an executed test failure after usable collection;
it is never a skip or an alternative implementation.

## Proof and custody boundaries

- `corpus.json` contains independent synthetic inputs, source-derived baselines
  and exact expected rules. `binding.py` constructs trusted and requested inputs
  independently and preserves each original vector's rejection category.
- The JSON size-limit vector uses valid JSON: 1,048,577 spaces followed by
  `0`. The same case accepts a valid value exactly at the 1 MiB limit, so
  malformed JSON cannot substitute for the size-limit rejection.
- Native command and wheel JSON files are literal test-data projections of the
  frozen declaration. They contain no mutable workflow status or runtime grants.
- The TypeScript file-enumeration probe proves the positive and negative type
  fixture was selected. The original typecheck must separately succeed. Its
  normal incremental-build reuse is not represented as a fresh semantic pass.
- Generator tests invoke the actual producer twice, preserve the original
  inputs, test a same-length one-byte output change, require read-only refusal,
  and restore only that private fixture stimulus for the positive control.
- Builds use exact copies of nonignored candidate inputs. Every original input
  remains byte/mode checked. Only the explicitly named dependency/build outputs
  may be added; unexpected source or configuration additions fail.
- Isolated frontend builds and frontend generator probes use one setup path
  for both the frontend and separate OpenAPI generator locks, with the declared
  offline `npm ci` commands. The generator imports Prettier from the frontend
  dependencies; the build typecheck includes the inherited oracle's pinned
  generator TypeScript import. Setup permits only those two `node_modules`
  subtrees; source changes and unrelated outputs still fail before and after
  each command. The build additionally permits its declared `frontend/dist`
  output, and generator probes permit only their three declared generated files.
- The original smoke command still builds an sdist and its extracted wheel.
  The additional consumer installs that exact wheel and runs from a separate
  owned tree outside both source roots, checking installed module origins and
  all five resource bytes. An undeclared-resource negative supplies a mutated
  archive at the original smoke owner's build-result boundary; that explicit
  fixture seam is not build or installed-consumer success evidence.
  Additional consumer checks may be appended after the exact original probe;
  changing an original statement or any archive-validation logic still fails.
- Initial build-dependency qualification checks actual static/dynamic named
  requirements and isolated versions, missing-wheel refusal with no index, and
  tamper refusal before the installer. Those controls grant no product credit.
- Evidence lives under private `build/slice021` directories with 0600 files.
  Child source/build processes use umask 022. Successful owned temporary copies
  are removed through their exact owner; failed copies and diagnostics remain.

No Git staging, commit, workflow mutation, public publication, provider call or
credential acquisition is part of these fixture entry points.
