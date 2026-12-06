# Human permission catalog content

The private `configuration_human_permissions` helper checks the human permission
vocabulary selected by a deployment profile. It preserves the existing federation
policy convention: `human_access.permission_catalog_digest` hashes the complete
raw `human-access.json` file, including its formatting. It does not hash canonical
JSON, a permissions subsection or the agent role catalog.

## Owner and inputs

`_check_human_permission_catalog` accepts concrete immutable byte snapshots of the
profile, release manifest, supplied catalog and packaged catalog. Each is bounded
to 1 MiB and strictly parsed as a JSON object, rejecting duplicate members,
nonfinite numbers, unsupported numeric/Unicode values and excessive structure.
The profile and manifest must come from the existing authenticating facade.

`verify_configuration_references` requires `raw_permission_catalog` with no
default and captures `DATA/human-access.json` once from its fixed packaged
location, using a read of at most 1 MiB plus one rejection byte before either
original signature verification path. Its callers cannot choose a path, supply the
packaged snapshot, override the registry-carrier ID or submit a preverified result.
The helper itself performs no I/O. Its registry-carrier ID must be the immutable
ID returned by the same facade invocation's existing reference check.

The supplied and captured catalog bytes must agree exactly, and their raw SHA-256
must equal the profile's required digest. Exactly one release artifact must match
that digest and `catalog_id=policy:aep-policy`. The artifact must have
`kind=policy`, `origin=first_party`, `transport=https` and `digest_kind=blob`, and
must be distinct from the registry carrier. Missing, duplicate, ambiguous or
incorrect declarations fail with fixed diagnostics that exclude input content.
No installed resource is changed and no artifact is fetched.

## Observations and proof boundary

The frozen private result retains the selected artifact ID, exact catalog bytes,
raw digest and captured-resource digest. Its representation omits the content,
and `qualified_for_runtime` is fixed false. Inputs remain unchanged.

The helper alone does not authenticate a release. Matching an installed resource
proves vocabulary identity only; it does not prove current database grants or a
running server's loaded snapshot. It grants no role, installation permission,
configuration admission, import or activation authority, and makes no complete
dependency-closure claim.

The facade composes this helper after its existing assembly, reference and
selected-model checks. It passes the same assembly profile bytes, authenticated
manifest bytes and checked registry-carrier ID, and returns the private frozen
observation as `human_permission_catalog`. Both original independent signature
paths and the shared schema snapshot remain mandatory. Replacing the installed
file after capture cannot alter this invocation's observation. No installed
resource is written and existing federation digest behavior is unchanged.

## Focused checks

`tests/unit/test_configuration_human_permissions.py` covers the current packaged
content, raw formatting identity, permission changes, profile/release joins,
registry separation, malformed and bounded inputs, input immutability, sanitized
errors and the private result's limits. Synthetic release declarations in these
tests are not signature or runtime qualification.

`tests/unit/test_configuration_permission_assembly.py` covers actual independently
signed positive and negative compositions using the pinned local Cosign verifier,
exact internal forwarding, captured-file replacement, input bounds, no public
snapshot/carrier override and sanitized package-read failures. These cases require
`AEP_COSIGN_EXECUTABLE`; a skipped native case is not verification evidence.
Existing `test_configuration_assembly.py` declarations and model-content negatives
continue through the same facade with the now-required catalog input.
