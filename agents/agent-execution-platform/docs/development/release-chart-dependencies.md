# Authenticated packaged chart dependency closure

Add a separate offline `verify_release_chart_dependencies` boundary. Preserve
`verify_release_archives` and its deliberately opaque dependency observations.
The new entry authenticates the original manifest, trust, catalogs and payloads
through `verify_release_artifacts`, then proves locked packaged-chart closure.
It accepts the same explicit original keyword inputs as `verify_release_archives`:
`raw_manifest`, `detached_signature`, `trust_policy`, `public_key_pem`,
`bundle_bytes`, `cosign_executable`, `packaging_catalog_bytes`,
`deployment_catalog_bytes`, `configuration_schema_bytes`, `artifact_root`,
`payload_paths`, optional `limits`, and required `cancel_event`. Never accept a
caller-created verification result, success flag or ambient repository mapping.

The selected initial format is `helm-v3.19.0-v2-exact-packaged-v1`: v2 charts,
packaged children and exact canonical SemVer versions. Helm v3.19.0 is the
explicit lock-serialization reference, not a selected or qualified deployment
Helm version. Exact release Helm/Flux toolchain qualification remains separate.
Reject version ranges/coercion, legacy requirements files, unpacked children,
repository aliases and unsupported schemes. These are explicit format limits;
do not add compatibility fallbacks or describe them as general Helm support.

The pure module exposes `parse_chart_dependency_contract` with keyword-only
`raw_chart_yaml: bytes`, `raw_chart_lock: bytes | None`, exact
`cancel_event: threading.Event`, and finite absolute monotonic `deadline: float`.
It performs no filesystem, network, process or authentication operation. Reuse
the accepted private `_ChartLoader` policy with a local bounded YAML event and
construction pass; keep the pure lane independent of composition's new private
reader parameters. Preserve duplicate-key, alias, tag, document and type checks.

Require `apiVersion: v2`, safe ASCII chart names and exact canonical parent and
dependency SemVer strings. Names are nonempty safe basenames, with no leading
dot/underscore, separators, controls, dot or parent components. Aliases use
ASCII letters, digits, underscore and hyphen. Bound consumed strings to 512
characters. Dependency strings are printable ASCII without trimming or coercion;
this avoids silently reproducing Helm sanitization for a wider input language.
Canonical SemVer permits valid prerelease/build identifiers, rejects leading
`v`, numeric leading zeros, ranges and whitespace. Do not change other metadata
or existing release schemas to widen this boundary.

Dependency maps have required nonempty `name`, `version`, `repository` and only
optional `condition`, `tags`, `enabled`, `import-values`, `alias`. Reject null,
unknown keys and wrong scalar/container types. Tags are duplicate-free bounded
string lists; enabled is an exact bool. Import values are bounded strings or
exact `child`/`parent` string maps. Empty optional strings/lists and false enabled
are valid and omitted by Go's `omitempty`; observe an empty alias as absent.
Conditions, tags and import values never prune closure or execute value merging.
Require unique effective dependency names, using alias when nonempty.

Absent or empty dependencies require an absent lock and produce no lock digest
or hash input. Explicit null dependencies reject. Nonempty dependencies require
`Chart.lock` with exactly `generated`, `digest`, `dependencies`. The timestamp is
bounded quoted RFC3339/RFC3339Nano text with a valid date/zone, seconds 00–59 and
at most nine fractional digits. Preserve the JSON-tag-only YAML policy; do not
mutate global resolvers to accept timestamp objects. This strict accepted-input
choice is not a claim that Helm always emits one quoting style. Generated time
is neither freshness authority nor part of the lock digest.

Each lock row has exactly name/version/repository and matches the corresponding
declaration literally and positionally. Require equal nonempty lengths. Distinct
aliases may yield repeated identical lock rows; preserve them for hashing.
Require `sha256:` plus 64 lowercase hex digits and reproduce Helm v3.19.0 HashReq:
Go JSON of `[requestedDependencies, lockedDependencies]`, then SHA-256. Struct
field order is name, version, repository, condition, tags, enabled, import-values,
alias; arrays retain order, import-value map keys sort, empty optional fields
omit, and strings use Go JSON escaping including `<`, `>` and `&`. Never use
sorted-object JSON or RFC8785 as a substitute. The supported locked case has
nonempty slices; the empty case invents no null-versus-empty hash equivalence.

Repositories are explicit absolute HTTPS or OCI URLs with an ASCII host, optional
valid numeric port and safe slash-separated path. Reject credentials, query,
fragment, percent escapes, dot segments, blank/file/plugin/alias repositories.
Preserve literal spelling and any trailing slash. An HTTPS index URL does not
identify its archive URL: report declaration consistency only. The signed
inventory and actual archive digest independently supply byte identity.

Frozen/slotted `ChartDependency` contains declaration_index, name, version,
repository and nullable alias; effective_name is derived. Frozen/slotted
`ChartDependencyContract` contains fixed format_id, chart_name, chart_version,
chart_yaml_sha256, nullable chart_lock_sha256 and lock_digest, repr-suppressed
nullable hash_input bytes, and a tuple of dependencies. No raw YAML or mutable
containers escape. Hash input exists for independent serialization comparisons.

The composition owner may factor `_inspect_chart_files(data, artifact, budget,
*, cancel_event, deadline=None, depth_offset=0)` to return the original inspection,
immutable relative regular-file path/bytes pairs, and maximum member path depth.
The maximum includes empty directories. Return only after exhaustive existing
TAR, padding, metadata, origin and member checks. Existing `_inspect_chart`
returns only the inspection with default private parameters, preserving its
behavior. A private optional deadline on metadata parsing may support the new
owner; the pure parser does not depend on that change. No shared TAR reader edit.

Require at least one authenticated chart and process artifact IDs deterministically.
Graph nodes use artifact IDs; a separate archive-digest cache avoids reparsing.
Rehash concrete bytes before caching and enforce per-artifact name/version/origin
checks even for shared parsed bytes. Only direct `charts/<safe-basename>.tgz`
regular members are child packages; filenames are not identity. Reject unpacked
child directories and other charts content. Empty `charts/` is harmless. Permit
an opaque `.tgz.prov` sidecar only beside its matching package; its parent bytes
are authenticated but its signature/provenance remains unverified.

For every declaration, require exactly one physical package and one chart ID
among the parent's signed dependencies matching name, version and actual archive
digest. Every package must be consumed by at least one declaration. Different
aliases may share one package. Duplicate physical packages resolving the same
name/version are ambiguous even with identical bytes. Multiple matching signed
IDs are ambiguous; unrelated shared bytes elsewhere in inventory are permitted.
Signed dependencies may include other build artifacts; do not pretend all are
Helm children or weaken the existing authenticated inventory closure.

Validate transitive package closure, reject active-stack cycles and preserve
declaration-order edges. Traverse each root/alias occurrence even on cache hits;
charge occurrence work and recheck depth/cancellation. Retain unique result edges
by parent artifact ID and declaration index. A cached shallow subtree cannot
bypass the depth checks of a later deeper occurrence.

Use one cumulative Budget: existing 16 MiB/4,096 members/depth eight defaults
and 64 MiB/10,000/depth 32 hard ceilings. Charge distinct parsed compressed
inputs, expanded TAR and member contents without resetting across roots or
children; parent member charging includes embedded compressed bytes. At most
200 chart artifact nodes and 4,096 traversed edge occurrences are permitted.
Retain metadata caps of 1 MiB, 100,000 YAML events and depth 32. Local member path
depth and cumulative nested path depth both obey max_depth. A child's offset
adds the components from its parent chart root to the vendored package; compare
that offset plus every child member's path depth, including cached directories.
Bound composed observation metadata to 1 MiB before returning.

Start one non-resettable 120-second closure deadline after original authentication
and immediately before reopening chart payloads. Existing authentication deadlines
remain separately applicable; this is not a bound on the whole signature chain.
Check cancellation/deadline around bounded reads, decompression and YAML construction,
at parser events, TAR members/budget charges, digest chunks and graph edges.
A private guarded Budget subclass may supply checks inside the existing TAR
reader. Preserve exact cancellation as `RuntimeError('verification_cancelled')`.
Checks are cooperative, not preemption of Python/C parser calls. Close descriptors
before the final guard and return; exceptions also close owned descriptors.

Frozen/slotted `LockedChart` contains artifact_id, name, version, archive_digest,
chart_yaml_sha256 and nullable chart_lock_sha256/lock_digest. `LockedChartEdge`
contains parent_artifact_id, declaration_index, dependency_name, effective_name,
version, repository_declaration_sha256, child_artifact_id, child_archive_digest,
and relative member_path. `VerifiedReleaseChartDependencies` retains the original
VerifiedReleaseArtifacts with suppressed repr, fixed format_id, deterministic
chart/edge tuples, inspected_bytes, inspected_members and traversed_edge_occurrences.
Its scope is `authenticated-locked-packaged-chart-closure`; evidence_verified,
repository_origin_verified, rendering_verified and qualified_for_runtime are
fixed false with no constructor override. It conveys no mutable path lease.

`ChartDependencyError(ValueError)` admits only static codes chart_dependency_format,
chart_dependency_lock, chart_dependency_inventory, chart_dependency_graph,
chart_dependency_limit and chart_dependency_deadline. Preserve errors from the
existing authentication/payload/archive owners, never reclassify cancellation,
and map new parser/type/overflow/recursion failures without input-derived messages.
Never return partial success. No extraction, dependency update, Helm execution,
network operation, new route, service or runtime activation is introduced.

Verify independent retained HashReq vectors, exact omission/ordering/escaping,
alias reuse/collision, malformed or unsupported inputs, all identity joins,
ambiguous/missing/extra packages, transitive substitutions, shared DAGs, cycles,
deep cache hits, cumulative limits, cancellation and descriptor cleanup.
Actual-signature semantic negatives use freshly signed original inputs and prove
the earlier owner succeeds; preserve original-signature negative controls.
Repeat the same accepted cases against fresh source and an ordinary installed
wheel outside the checkout with exact origins and dependency checks. Expected
lock hashes must not be computed by the implementation under test.

The seven-file component is integrated after independent review with zero scoped
findings. The same 410 unique cases pass in source and ordinary installed-wheel
runs, with 13 independent argument-snapshot controls in each mode. Cleanup
evidence covers 444 joined children and 332 absent temporary roots; installed
parity covers 517 Python files. These are repeated modes, not additive unique
cases. The combined integration check passes 1,381 unit cases across chart and
source-accounting components; one native Cosign case is skipped there and remains
covered by the separately retained signed qualification.

Repository-origin, rendering, runtime, whole-application, complete network
isolation and elapsed 120-second qualification remain unproved. Broader FEAT-026
delivery and original whole-slice acceptance are unchanged. The selected
serialization follows the tagged [Helm resolver](https://raw.githubusercontent.com/helm/helm/v3.19.0/internal/resolver/resolver.go)
and [dependency structure](https://raw.githubusercontent.com/helm/helm/v3.19.0/pkg/chart/dependency.go).
The byte-closure boundary deliberately does not run [Helm dependency build](https://helm.sh/docs/helm/helm_dependency_build/).
