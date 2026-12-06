# Agent runtime package proof

The application has one optional `agent-runtime` extra, pinning
`openai-agents==0.24.0` in the existing `pyproject.toml` and `uv.lock`.
SDK optional features remain disabled. The complete raw lock's SHA-256 is the
dependency identity; its unselected entries do not become installed dependencies.

Ordinary wheel builds include a byte-exact projection at
`ai_support/data/agent-runtime.uv.lock`. The private `build_py` hook reads only the
root `uv.lock`, which must be a nonempty regular non-symlink file no larger than
1 MiB. It overwrites stale build output regardless of timestamps and never writes
the projection into the source package. The source archive includes the original
root lock and build hook; building its wheel uses that archived lock. The hook
itself is excluded from the runtime wheel.

The existing smoke checks source, source-archive, wheel and installed resource
bytes for exact equality and prints their hashes and the installed resource's
origin. The SDK proof also retains these observations in its evidence directory.
Neither whitespace nor newline changes are normalized. Editable development stays
available, but this resource belongs only to ordinary wheels: source/editable
execution cannot substitute a checkout lock for a missing installed resource.
This adds no configuration admission or image/runtime qualification.

Run the existing smoke owner from a development environment:

```bash
uv run --locked python scripts/smoke-wheel.py --agent-runtime
```

The ordinary smoke command retains its default behavior. The selected proof
builds an sdist and its wheel, exports the selected locked requirements into
private evidence, retains compatible wheel archives with their lock hashes,
and installs into a fresh private environment outside the checkout. The derived
requirements export is an observation, not a second editable lock. Installation
uses the `agent-runtime` extra, no default development groups, binary dependencies
and a non-editable application wheel. The build and dependency preparation may
download from the public Python package index; credentials are not forwarded.

The consumer imports the SDK, its public model adapter, sandbox module and
application without invoking a model, tool or provider. SDK tracing is disabled.
The installed consumer runs under macOS `sandbox-exec` with the existing
network-only deny profile. A loopback connection must fail with an OS permission
denial before a second Python audit hook blocks socket operations and child
execution. Both controls are exercised before imports. An unavailable OS profile
fails explicitly; other platforms do not silently receive a weaker passing proof.
Dependency preparation remains outside this network-denied consumer window.

Verification compares the exact distribution set, versions and active
`Requires-Dist` declarations with the selected resolution. It checks each retained
archive hash, wheel `METADATA`, `WHEEL` and `RECORD`, installed payload bytes and
import origins. Only the explicit uv installer metadata, application direct-URL
receipt and exact generated script transformations are accepted; arbitrary
rewritten payloads remain errors even when their installed RECORD is rewritten.
The initial uv installer profile checks its exact `INSTALLER` bytes and generated
POSIX scripts, including the quoted shell launcher for long interpreter paths.
These transformations follow the pinned
[uv wheel installer](https://github.com/astral-sh/uv/blob/0.13.12/crates/uv-install-wheel/src/wheel.rs);
they are not exemptions for arbitrary script changes.

The command prints its retained evidence directory. Source distribution, wheel,
dependency archives, selection, consumer target and result remain there; the
temporary consumer and build caches are cleaned up. Evidence binds Python,
implementation, ABI and platform. A local macOS result does not qualify the
Linux/amd64 coordinator image. No coordinator executable, image build, Pod,
runtime grant or complete configuration dependency-closure approval is produced.

The pinned uv local-wheel metadata is checked exactly: the application wheel's
`direct_url.json` names the retained local archive with empty `archive_info`, and
`uv_cache.json` contains only that archive's observed Unix ctime, null commit and
tags, and empty environment/directory maps. These installer records do not
establish archive integrity; the proof independently hashes the complete retained
wheel and compares its payload bytes. Unknown metadata and altered timestamps
fail closed. See uv 0.13.12 [cache metadata](https://github.com/astral-sh/uv/blob/0.13.12/crates/uv-cache-info/src/cache_info.rs)
and [timestamp selection](https://github.com/astral-sh/uv/blob/0.13.12/crates/uv-cache-info/src/timestamp.rs).

Standard optional labels in an entry point such as `mcp.cli:app [cli]` are parsed
only to reconstruct the exact installer-generated script. They do not activate
that dependency extra, expand the selected dependency set, or execute its CLI.
This follows the [entry-point specification](https://packaging.python.org/en/latest/specifications/entry-points/)
and [uv 0.13.12 script parser](https://github.com/astral-sh/uv/blob/0.13.12/crates/uv-install-wheel/src/script.rs).

Local file URLs are checked by exact decoded absolute archive path, with an empty
authority and no query, fragment or control characters. Literal `+` remains a plus;
percent encoding never invokes form-style plus-to-space decoding. This accepts
uv's local-version wheel URLs without accepting a different archive or weakening
archive hashing. Before grading, the proof retains bounded file identities,
sizes and modes plus the known installer metadata and RECORD bytes from paths
already walked inside the owned consumer. Both collection and verification first
bind the reported prefix to the independent environment path owned by the smoke
command; the report cannot select a different traversal root. Other payload content is retained only
as hashes. A content mismatch records the distribution, relative filename,
check and expected/observed hashes and sizes before temporary cleanup.

The sole environment-root installer file outside wheel RECORDs and the unchanged
venv bootstrap is uv's `.lock`: a regular, empty file with Unix mode `0666`.
This exact shape follows the pinned
[interpreter lock owner](https://github.com/astral-sh/uv/blob/0.13.12/crates/uv-python-interpreter/src/interpreter.rs)
and [lock-file creation](https://github.com/astral-sh/uv/blob/0.13.12/crates/uv-fs/src/locked_file.rs).
Nonempty files, symlinks, other names or different modes do not receive this
allowance. The private consumer's enclosing temporary directory protects access.

## Fresh complete smoke evidence

The raw-lock probe uses explicit Python `-B` alongside isolated mode. Isolated
mode ignores the inherited bytecode environment setting, so the flag is needed
to prevent the probe itself from adding an unowned `.pyc` before strict package
verification. No extra payload exemption is added.

Seven existing focused controls and scoped quality checks pass. One fresh full
smoke passes in 18.80 seconds, with a separate successful post-exit verifier and
independent evidence review. It binds 54 distributions and 6,269 payload files,
exact raw-lock bytes in source/sdist/wheel/installation, actual import origins,
unchanged source/build inputs and exact process/cache cleanup. All five earlier
full-smoke failures remain recorded, including the probe-created bytecode failure.
This evidence qualifies local macOS package installation only; it does not prove
Linux image equivalence, live provider behavior or runtime authority.
