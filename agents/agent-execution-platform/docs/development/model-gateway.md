# Private model gateway loading

This component implements the private registration, boot, whole-publication load
and acknowledgement protocol described in
[model-provider administration](../contracts/behavior/model-provider-administration.md).
It does not establish production model readiness. The executing gateway runtime
observer is unavailable: `require_executing_runtime` refuses every positive load.
Signed image and lock declarations describe expected bytes; they are not evidence
that those bytes execute in the current gateway process.

## Authority and wiring

The existing protected registrar creates a `model-gateway` registration from the
actual leaf certificate and designates it for one deployment and environment.
The global certificate fingerprint uniqueness constraint remains intact.
`RegisteredLifecycle` retains its existing `lifecycle-jobs` behavior. A gateway
cannot register, designate, replace or revoke itself.

`GatewayApplication` must use the existing `private_config` TLS listener with
`CERT_REQUIRED` and `peer_from_scope`. Its `GatewayControl` must be constructed by
the protected control owner with its checked migration binding, server-selected
scope and actual `Domain`. It is deliberately absent from the public API. Do not
give the public API, lifecycle runtime or gateway process migration credentials
to mount this application. M36 grants those callers no gateway table access.

The fixed POST routes beneath `/internal/v1/model-gateway` are:

| Route | Body | Effect |
| --- | --- | --- |
| `/boot` | Operation ID, expected designation/boot epoch, fresh boot ID | Boot CAS |
| `/loads/prepare` | Operation ID, genuine pending publication ID, designation/boot | Issue immutable whole-P load |
| `/loads/{load_id}/inputs` | Operation ID, load ID, designation/boot | Return bounded original verification inputs |
| `/loads/{load_id}/acknowledge` | Operation ID, load ID/generation, designation/boot, four loaded digests | Retain historical load assertion |
| `/loads/{load_id}/status` | Operation ID, load ID, designation/boot | Read current authoritative association |
| `/catalog/discover` | Approved project, ordered cursor and current boot pins | Read at most eight pending selectors; no dispatch authority |
| `/catalog/claim` | Original catalog operation, project and boot pins | Retain one exact staged-credential claim |
| `/catalog/dispatch` | Original operation, claim and boot pins | Grant one committed send decision |
| `/catalog/complete` | Exact claim and bounded sanitized observation | Retain one correlated outcome |
| `/catalog/status` | Original operation and boot pins | Read retained catalog metadata |

Registration, instance and scope come from the verified peer and protected
registration. Request bodies cannot supply authority flags, expiry extensions,
qualification success or replacement credentials. Boot and load command replay
returns its immutable receipt without restoring any head, local state or expiry. A new
operation must pass current fences even when its content resembles an old one.
Catalog dispatch replay never restores send permission. See
[staged credential catalog observation](model-catalog-check.md) for its separate
claim, custody, uncertainty and composition boundaries.

## Loading and activation

The C10 owner supplies a genuine immutable pending publication and original
signed payload, registry, release, model artifacts and public trust inputs.
`GatewayLoader.load_pending` runs `verify_configuration_references`, checks every
exact signed project mapping, verifies the complete mapping set and invokes the
fixed executing-runtime observer before changing local state. The cosign binary
path is protected local setup, never an input from the request.

The initial profile uses one load ID for the complete publication and one
designated gateway. Its mapping digest covers the canonical ordered declaration
list. Every process starts with empty holders. Each model has at most one ACTIVE
and one PENDING immutable snapshot. Loading or acknowledging B leaves active A
unchanged. Acknowledgement requires installed bytes; it is historical evidence,
not continuous liveness, old-process quiescence or independent runtime proof.

The final C10 transaction owns complete affected-set discovery and current
publisher authority. It acquires sorted tenant/project guards, deployment guard,
gateway designation/registration/boot, connection/model rows and operation/load
rows in that order. Gateway-only boot and designation do not acquire tenant locks
after their deployment guard. Network, signature verification and loading happen
outside the SQL transaction.

Within that single final transaction C10 invokes `validate_publication_loads`
and `promote_publication_loads`, then updates every actual model head and the
global active publication. It rechecks complete membership, authority, exact
predecessors, all fences and finite qualification/load expiry after waits and
before commit. Changed sets retry; partial activation is prohibited.

M36 binds each non-null M11 active model revision to exactly one active gateway
association in the same tenant, project, configuration and environment. Deferred
foreign keys enforce agreement in both directions at commit. Deactivation must
clear both the model active revision and the association's active load/revision
in the same transaction. Existing orphan active heads fail migration; migration
does not invent associations or adopt historical success. Fresh migration and
replay require an explicit transaction before any SQL mutation. Under its table
lock, the exact table owner temporarily removes FORCE for global predecessor
validation while ordinary runtime RLS remains enabled, then restores FORCE before
success; SQL errors require rollback. Replay also rejects historical orphans.
No role receives bypass privileges. Subsequent constraints use
[PostgreSQL's referential integrity enforcement across RLS](https://www.postgresql.org/docs/18/ddl-rowsecurity.html)
and their
[deferred checks](https://www.postgresql.org/docs/18/sql-createtable.html)
permit the atomic multi-table transition.

The protected association index discovers candidate affected scopes. It must
agree with the exact signed predecessor mapping set; after acquiring project
guards, the owner reads and rechecks each actual RLS-scoped model head. The index
does not replace model or project authority.

`current_model_snapshot` requires a fresh authenticated database-current status
and matching local bytes. Network failure never falls back to cached authority.
The dedicated protected status reader derives and locks project scopes from the
genuine immutable signed pending record; it does not restore the historical
human publisher session. Session expiry therefore does not revoke a retained
active association. Current designated peer, registration and boot remain
mandatory, and status only reports current database metadata. It supplies no
current human authority, provider reachability or runtime observation. Prepare,
acknowledgement, input retrieval and final activation retain the current publisher
authority and fresh fences required by their owners.
Preparing B does not invalidate A merely by advancing the issuance generation.
The latest candidate's draft/validation/review/failure state does not erase the
separate active revision; explicit disabled or revoked state denies use.
The returned mapping is not per-request model effect admission; ordinary dispatch
still requires its owning permission and budget path.

## Remaining qualification

The separate [installed catalog command](model-catalog-check.md#installed-process-command)
consumes original protected inputs and owns signal-driven joined shutdown for
catalog observations. It does not supply the inference-runtime observation or
installation-origin publication required below.

The runtime observer requires the protected workload/process owner's evidence of
the current executing gateway artifact and runtime lock, bound to its actual
registration, designation, boot and issued load. A caller-supplied digest,
acknowledgement or successful predicate cannot substitute for that producer.
No observer callback, proof boolean or new attestation service is introduced.
The fixed seam is `require_executing_runtime(expected_load_bytes=...,
selected_runner_artifact_id=..., selected_runner_digest=...,
runtime_lock_sha256=...)`: the exact issued
load bytes carry the expected scope, registration, designation, boot, generation
and publication/release binding. Parsing that tuple does not authenticate it.
Selected model-runner pins and the executing gateway digest remain distinct;
their compatibility cannot be established by assuming those hashes are equal.

Unit tests exercise strict parsing, modeled ACTIVE/PENDING transitions, refusal
of missing runtime observations, request cancellation cleanup and control-channel
failure handling. They do not qualify SQL transactions, TLS, signed artifact
composition or executing runtime. Integration additionally requires central
M34/M35/M36 migration wiring, the accepted C10 and mapping producers, actual TLS
registration/boot controls and PostgreSQL atomicity/rollback checks. Deployment
mounting and positive executing-runtime qualification remain explicit gates.

## Inert process profile and declared closure

The first process component implements inert records and pure CPython 3.12
code/binding canonicalization. It observes no process, authenticates no artifact
and grants no runtime admission. `runtime.py` keeps its positive refusal.
Expected provenance and declared observations have distinct closed types.

Implementation is limited to `model_gateway/process_records.py`, `process_code.py`
and their two focused unit files. Records are exact native frozen/slotted dataclasses with
private representations. Reject subclasses and coercion before callbacks. No
filesystem, network, target import, compilation, live object traversal or process
startup belongs to these APIs:

```text
canonicalize_code_object(code: types.CodeType) -> bytes
encode_process_profile(value: ProcessProfile) -> bytes
decode_process_profile(raw: bytes) -> ProcessProfile
encode_expected_closure(value: ExpectedClosure) -> bytes
decode_expected_closure(raw: bytes) -> ExpectedClosure
encode_declared_observation(value: DeclaredObservation) -> bytes
decode_declared_observation(raw: bytes) -> DeclaredObservation
compare_declared_closure(profile, expected, observed) -> ClosureComparison
```

`ProcessProfile` has exactly these fields:

| Field | Selected value or rule |
| --- | --- |
| `format` | `aep.gateway-cpython-process.v1` |
| `platform`, `implementation` | `linux/amd64`, `cpython` |
| `python_version` | `3.12.<patch>` with canonical unsigned decimal patch |
| `cache_tag`, `soabi` | `cpython-312`, `cpython-312-x86_64-linux-gnu` |
| `startup_mode` | `isolated_no_site` |
| `integrity_scope` | `trusted_cpython_declared_closure` |
| `image_identity_mode` | `direct_oci_manifest` |
| `gateway_artifact_id` | `image:aep-backend` |
| `gateway_manifest_sha256`, `application_wheel_sha256` | Lowercase SHA-256 |
| `runtime_lock_sha256`, `collector_member_sha256` | Lowercase SHA-256 |
| `expected_closure_sha256`, `trusted_base_sha256` | Lowercase SHA-256 |
| `native_symbols` | Sorted unique tuple of trusted-base symbolic references |
| `runner_artifact_id` | Existing selected runner artifact ID grammar |
| `runner_manifest_sha256`, `compatibility_profile_sha256` | Lowercase SHA-256 |

`ExpectedClosure` contains exactly `format=aep.gateway-expected-closure.v1`,
`application_wheel_sha256`, `runtime_lock_sha256`, `code_records`, `bindings` and
`roots`. `ExpectedCodeRecord` contains exactly `code_id`, `module_name`,
`member_path`, `source_sha256`, `canonical_code` bytes and
`canonical_code_sha256`.

`DeclaredObservation` contains exactly `format=aep.gateway-declared-observation.v1`,
`profile_sha256`, `code_records`, `bindings` and `roots`.
`DeclaredCodeRecord` contains the expected record's code identity, bytes and code
hash fields, but no `source_sha256`. All record collections are tuples; IDs are
unique. Canonical encoding rejects duplicate or unordered record IDs and roots.

`BindingRecord` has exactly `binding_id`, `kind`, `code_id`, `native_symbol`,
`value_bytes` and `edges`. Edges are sorted unique `(label, target_binding_id)`
pairs. Unused payloads are `None`.

| Kind | Payload and edges |
| --- | --- |
| `function` | Code ID; `default:<index>`, `kwdefault:<name>`, `cell:<index>:<name>`, `global:<name>`, `builtin:<name>` |
| `module` | `attr:<name>` edges |
| `class` | `base:<index>` and `attr:<name>` edges |
| `staticmethod`, `classmethod` | Exactly one `function` edge |
| `property` | At least one of `get`, `set`, `delete`, targeting functions |
| `value` | Tagged immutable `value_bytes`; no edges |
| `native` | Symbol declared by the profile; no edges |
| `runtime_slot` | Tagged declared type `dict`, `list`, `set` or `bytearray`; no edges |

Every ID resolves with the required target kind. Ordered indices are contiguous;
duplicate/dangling IDs, unreachable binding nodes and unknown native symbols refuse.
Unreferenced code declarations are allowed and remain part of the comparison.
Explicit-ID graph cycles are allowed without recursive expansion. Runtime slots
carry no observed contents and always prevent complete equality.

The code canonicalizer accepts only `type(code) is types.CodeType`, directly
reads CPython 3.12 attributes and emits exactly:

```text
format = aep.cpython312-code.v1
argcount, posonlyargcount, kwonlyargcount, nlocals, stacksize, flags
code_bytes, consts, names, varnames, freevars, cellvars
filename, name, qualname, firstlineno, linetable, exceptiontable
```

Preserve filename and line metadata. The future expectation compiler must use
the release-selected expected filename rather than adopting an observed one.
Constants use closed tags: `none`, `ellipsis`, exact `bool`, canonical signed
decimal `int` text (no leading zeros or negative zero), finite `float` encoded
as 16 lowercase IEEE-754 binary64 hex digits, `complex` as two such finite
encodings, valid Unicode `str`, canonical-base64 `bytes` with recomputed SHA-256,
ordered `tuple`, canonical-byte-sorted `frozenset` without duplicate encodings,
or nested `code`. Reject unsupported values and subclasses before hashing,
equality, iteration or conversion. Never use repr, pickle, marshal, disassembly
text, eval or target execution. Negative zero remains distinct; NaN/infinity
refuse. These are code-object fingerprints, not adaptive instruction memory.

Use existing `canonical_json`/`strict_json` after exact-type preflight. Reject
unknown/missing fields, duplicate keys, JSON floats, invalid UTF-8/base64/hash and
noncanonical bytes. Detach caller data. Fixed bounds are 64 KiB/profile,
2 MiB/code, 16 MiB/closure, 128 module bindings, 4,096 code records, 8,192
bindings, 1,024 native symbols, 8,192 roots or aggregate edges, 100,000 nodes and
actual JSON depth 32. A byte/string constant is at most 256 KiB, integers at most
4,096 bits, IDs/names at most 256 UTF-8 bytes, member paths/filenames at most
4,096 bytes. Member paths are relative POSIX wheel paths without absolute,
empty, dot, dot-dot, backslash or NUL components. Charge repeated occurrences
and base64 expansion before allocation; refuse rather than truncate.

Comparison validates profile wheel/lock joins, the hash of encoded expectations
against `expected_closure_sha256`, and the encoded profile hash against the
observation's `profile_sha256`. Compare code identity/bytes, bindings and roots.
`ClosureComparison` contains exactly `profile_sha256`, `expected_sha256`,
`observed_sha256`, `content_equal`, sorted tuples `mismatched_code_ids`,
`mismatched_binding_ids`, `unresolved_slot_ids`, and fixed-false
`authority_granted` and `runtime_qualified`. Equality requires no mismatch or
unresolved slot; equality never authenticates a producer or grants authority.

Current-base local verification passes 98 focused code/record cases and 70
existing gateway cases. These checks cover canonical bytes, bounded expansion,
hostile types, graph joins and authority refusal; they do not qualify live
process observation, authenticated provenance or Linux/amd64 compatibility.

Tests cover changed code/constants/exception tables/names/filename/line data,
defaults/closures/globals/builtins/descriptors, distinct expected and observed
types, copied hashes without authority, unresolved slots, zero hostile hook
calls, invalid edges/native references, exact finite numeric encoding, alias
amplification and expansion limits, and strict canonical round trips.

Later process custody must use authenticated fixed bootstrap with `-I -S`:
`-I` alone still imports site hooks. Passive inspection cannot prove arbitrary
dynamic Python behavior. Retained process and pidfd identity, namespace device
and inode pairs, namespace-relative cgroups and direct OCI manifest identity
need actual Linux/amd64 qualification. Kubernetes image IDs and Docker config
IDs are not assumed to be manifest digests. Before/after samples do not establish
continuous integrity. The later collector's 1-MiB report bound is separate.

The CPython boundary follows the official [code-object contract](https://docs.python.org/3.12/c-api/code.html)
and [isolated/no-site startup options](https://docs.python.org/3.12/using/cmdline.html).
These reference semantics do not qualify the later collector.
