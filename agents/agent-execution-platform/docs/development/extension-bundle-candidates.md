# Selected extension-bundle candidate structure

`extensions.bundle_candidates.inspect_bundle_candidate` compares an existing
`EffectiveExtensionBundle` JSON byte string with three independently supplied
selected-component arrays: platform, mandatory tenant and project. A frozen
`BundleCandidateExpectations` supplies tenant/project IDs and the four scope,
policy and authorization revisions. All inputs remain unverified declarations.
This private inspector performs no registry lookup, installation, dispatch,
credential operation or current-authority admission.

The selected profile requires every tenant component to be mandatory. Optional
tenant placement is not defined by the current three-tier ordering and rejects
explicitly. Each input is at most 1 MiB; their total is at most 4 MiB. The selected
union is at most 500 components, retaining the existing 100-dependency and
100-role limits per component and strict JSON bounds. Cancellation accepts a
`threading.Event` and is cooperative between bounded JSON/schema and graph work.
It cannot interrupt an individual synchronous decoder or schema call.

## Exact scope, inventory and order

The candidate must match the independent scope and exact integer revisions.
Its components must be the exact disjoint union of selections, with unchanged
artifact digest, version, mandatory flag, roles and dependencies. All arrays use
the existing component schema. Unknown fields, duplicates, omissions, additions
and metadata matching the existing shared secret-pattern rules reject with a
content-free error. This finite metadata scan does not prove secret safety.

The leading identity segment must match both the declared origin and selected
array. The middle segment remains an opaque namespace; no current contract makes
it an owner ID or package namespace. No short-name alias resolution occurs.
Namespace consistency does not authenticate ownership or artifact contents.

Dependencies must exist, avoid self-references/cycles and never depend on a
higher tier. Platform components precede mandatory tenant components, which
precede project components. Ready platform/project nodes use lexical component-ID
tie-breaking. The independently supplied tenant sequence is preserved exactly,
including tenant hook order before project hooks. An incompatible dependency
rejects rather than reorders tenant controls. The candidate order must already
match this deterministic result; the inspector does not repair it.

## Detached result and proof limits

The frozen result contains canonical candidate bytes, their SHA-256, canonical
fingerprints of each selected array and the resolved component order. Its scope
is `selected-extension-components-structure`; `qualified_for_runtime` and
`declared_digest_verified` are fixed false and cannot be constructor inputs.

The public contract does not yet define normalization for `bundle_digest`.
That declaration remains unverified. The separate content fingerprint covers
the complete canonical candidate, including its declared digest and timestamp;
it neither validates a self-digest nor creates an effective bundle. Referenced
artifact digests are compared with selected declarations, without fetching or
verifying artifact bytes.

Focused tests exercise real structured bytes, adversarial substitutions,
mandatory sequence protection, graph bounds, cancellation and detached results.
The installed-wheel smoke executes a three-tier inspection. These are structural
and packaging checks. Authenticated inventories, active installations, current
permissions, policy approval, bundle-digest verification, executable containment
and runtime qualification remain separate obligations.

## Tools-view candidate membership

`inspect_tools_view_candidate` accepts an original `EffectiveToolsView` byte
string and the same three independent selected-component arrays and expectations.
Each original input is at most 1 MiB and their combined size is at most 4 MiB.
It validates the complete view schema and existing metadata patterns, then checks
the original decoded bundle scope before canonicalization. Integral floats,
exponent-encoded revisions and booleans retain the existing rejection behavior.
The existing bundle inspector still owns selection, mandatory sequence, dependency
and ordering validation; its checks are not replaced by the view schema.

Each availability row's `component_id` must exactly match a component in the
inspected embedded bundle. Empty availability and proper subsets are permitted.
Rows retain their order and duplicates; the inspector does not reconcile them or
infer permissions from state, dependency status or usage. Schema-valid combinations
remain declarations. The optional workspace binding receives structural validation
without a new scope or authority claim. An ID present in several bundles cannot
identify an observation's external provenance.

The frozen `InspectedToolsViewCandidate` retains canonical `view_json`, its
`content_sha256`, the actual inspected `bundle` result and ordered
`availability_component_ids`. Its scope is
`selected-extension-tools-view-structure`; `qualified_for_runtime` and
`declared_digest_verified` remain fixed false. Status changes affect the view
fingerprint while preserving the embedded bundle declaration and fingerprint.

Cancellation accepts a concrete `threading.Event` and is cooperative between
bounded phases and rows, including work in the existing inspector. Individual
synchronous JSON/schema operations remain non-interruptible. Failures return
`extension_tools_view_candidate` or `extension_tools_view_cancelled` without
retained input metadata or exception context. No network or credential operation
is performed; the metadata scan is not comprehensive secret-safety proof.

### Tools-view qualification

The complete existing bundle and new tools-view modules pass the same 224 cases
from source and an ordinary wheel rebuilt from its source distribution: 61 bundle
cases and 163 tools-view cases. Every setup, call and teardown passes; there are
no skips, failures, errors or xfails. Product origins and detached fixture bytes
are checked before and after both runs. The installed package preserves the
captured product, resource, runtime-lock and mandatory instruction contents and
passes its dependency check.

Structural checks do not authenticate current availability, selected inventories,
declared bundle digests, workspace capabilities or dispatch authority.
