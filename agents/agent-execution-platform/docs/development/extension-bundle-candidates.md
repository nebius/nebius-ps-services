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
