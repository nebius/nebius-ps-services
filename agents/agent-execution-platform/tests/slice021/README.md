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
The current package inputs include the Unix-socket pytest option and package
data for Knowledge and Memory migrations, current permissions and the mandatory
duty policy. The dependency lock and all seven build-wheel identities are
unchanged by these additions.

Locked and installed distribution names use the same
[PyPA name normalization](https://packaging.python.org/en/latest/specifications/name-normalization/):
lowercase names and collapse each run of dots, underscores and hyphens to one
hyphen. For example, installed `boolean.py==5.0` matches locked `boolean-py==5.0`;
a different version or an unlocked distribution still fails. This comparison
does not relax the exact identity and source requirements for a versionless root.

Initial locked `uv sync` and `npm ci` provisioning may fetch dependencies and
populate caches from the existing Python and npm locks. Separately, the isolated
build qualification uses exactly seven declared build wheels, fetched only from
their exact public lock URLs. The historical `build-dependencies.json`, including
its earlier source bindings, remains byte-exact. `common.current_build_sources`
separately requires the reviewed current `pyproject.toml` and raw `uv.lock`
bytes and regular-file modes. It rejects the historical pair, mixed pairs and
drift before preparation or download; current backend verification uses the same
check. This is one current composition, with no old-input fallback. Preparation
verifies the seven wheels' bytes, sizes and versions, qualifies that build
closure, and records private environment bindings. Qualification retains
no-index missing-wheel refusal and tamper refusal
before installation. The seven-wheel restriction applies to this build closure,
not to all initial backend, frontend, generator or design-validator dependencies.
Preparation refuses an existing preparation record. Verification installs nothing and
rejects missing qualification, changed sources or changed prepared identities.
Use `all` for a fresh combined checkout, including its separate design-validator
environment. Individual `backend` and `frontend` modes serve their respective
task checkouts; they do not establish the other lane's preparation.

The acceptance entry points preserve the original native commands:

```sh
AEP_COSIGN_EXECUTABLE=/absolute/path/to/pinned-cosign \
python -B tests/slice021/check.py backend
python -B tests/slice021/check.py frontend
AEP_COSIGN_EXECUTABLE=/absolute/path/to/pinned-cosign \
python -B tests/slice021/check.py combined
AEP_COSIGN_EXECUTABLE=/absolute/path/to/pinned-cosign \
python -B tests/slice021/check.py complete
```

Backend-containing lanes require the existing local Cosign v3.1.6 binary from
[release manifest verification](../../docs/development/release-manifest-verification.md).
The driver accepts only an absolute regular, non-symlink executable path and
passes it only to `backend-regression`; all other caller AEP variables remain
excluded. Native consumers verify the fixed platform digest before execution.
Preparation and acceptance never download this prerequisite. Frontend-only
checks do not require it. The regression command retains its original prefix
with a JUnit reporting suffix; acceptance rejects missing, duplicate, skipped,
failed or errored results and requires the real native role-artifact case.

The driver first verifies setup, then performs real framework collection. It
requires exactly 272 Python and 168 frontend framework vectors, with no missing,
duplicate, extra or skipped cases. Six separately enumerated native assertions
per lane cover generator, type and artifact boundaries. Complete coverage is
286 unique vectors and 453 lane-specific results including documentation.
An absent implementation is an executed test failure after usable collection;
it is never a skip or an alternative implementation.

The prerequisite transport and regression-report guards have a separate
lightweight harness check:

```sh
python -B -m unittest discover -s tests/slice021 -p test_native_prerequisites.py
```

This stdlib suite stays outside the frozen product pytest corpus. It verifies
environment isolation and missing/skipped proof rejection with synthetic inputs;
it does not execute those synthetic tools or establish cryptographic acceptance.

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
  The membership check keeps the original API and runtime corpus fixed.
  It compares changed declarations on both sides and rejects missing,
  duplicate or unlisted members. The 89 additional runtime definitions
  must follow from 12 named domain roots and match their canonical sources.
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
- The ordinary smoke command still builds an sdist and its extracted wheel.
  The additional consumer installs that exact wheel and runs from a separate
  owned tree outside both source roots, checking installed module origins and
  the verified resource digests. The five original paths remain required.
  Historical `human-access.json` retains its fixed migration bytes while
  `current-human-access.json` must match the current contract. The resource
  schema has its own size and digest. `wheel_probe.py` checks the exact
  current smoke source before loading it and preserves the original
  `VERIFY` prefix, command runner and wheel-member checks. The package
  predicate adds one Markdown clause for support instructions. An independent
  inventory and byte comparison covers every such file in both archives.
  The source file list admits only the three reviewed SDK additions
  `scripts/agent_runtime_proof.py`, `src/_aep_build.py` and root `uv.lock`.
  An undeclared-resource negative still supplies a mutated archive at the
  current smoke owner's build-result boundary; that fixture seam is not build
  or installed-consumer success evidence.
- The raw runtime lock is checked separately by the current smoke owner's
  `verify_lock_archives`, against the copied root `uv.lock` bytes before install.
  The sdist must contain that root lock and the build hook exactly once, and
  must not contain `src/ai_support/data/agent-runtime.uv.lock`. The wheel must
  contain exactly one generated lock with identical raw bytes and no build hook.
  This build-derived resource is not added to the original five schema resources
  or read from `docs/contracts`. Missing, duplicate or mismatched locks fail.
  Focused synthetic archive controls do not replace the actual build and
  outside-source installed-consumer stages.
- Initial build-dependency qualification checks actual static/dynamic named
  requirements and isolated versions, missing-wheel refusal with no index, and
  tamper refusal before the installer. Those controls grant no product credit.
- Evidence lives under private `build/slice021` directories with 0600 files.
  Child source/build processes use umask 022. Successful owned temporary copies
  are removed through their exact owner; failed copies and diagnostics remain.

No Git staging, commit, workflow mutation, public publication, provider call or
credential acquisition is part of these fixture entry points.
