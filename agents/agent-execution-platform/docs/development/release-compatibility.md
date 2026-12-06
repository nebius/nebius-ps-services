# Compatibility records and historical release manifests

`ai_support.release_compatibility.verify_release_compatibility` composes the
existing manifest authentication, catalog/inventory, payload and artifact
evidence-byte verifiers. The caller supplies their original inputs, exact
compatibility-record bytes, exact acceptance/compatibility catalog bytes and
the required `historical_manifest_inputs` dictionary.
Qualification files use the existing evidence root and digest-to-path mapping.
No caller-supplied verified record or passing boolean can replace these checks.

The signed manifest binds the record ID, exact record SHA-256 and subject digest.
The record needs no invented separate signer format: its selection is directly
authenticated by the manifest signature against the independently supplied
`ReleaseTrustPolicy` and public key. This proves the supplied trust-policy
snapshot's key membership; it does not prove that the caller supplied the latest
authoritative policy or authenticate individual qualification issuers.

`ContractRegistry` owns the record and subject shapes. Record bytes must use the
explicit compatibility encoding: UTF-8, object keys sorted by Unicode code point,
compact separators, unescaped non-ASCII characters and standard JSON escaping.
The existing strict JSON parser rejects duplicate members, invalid Unicode,
nonfinite numbers and excessive structure. Reformatting a signed record rejects.
This encoding is the compatibility contract, not a new generic RFC 8785 claim.

The subject is reconstructed from the authenticated manifest. It contains sorted
artifact descriptors with only `repository` and `evidence` removed, sorted
selected workload IDs, the three configuration/catalog digests, platform and
data-version interval, and upgrade edges with only `qualification_ref` removed.
All other array ordering is preserved. Encoded subject bytes must match exactly;
coercible values such as integer `1` and floating-point `1.0` cannot substitute
for each other. A location-only mirror preserves this subject while retaining
all existing payload, trust and evidence obligations.

The record pins both supplied catalog digests. Consumed catalog projections
require schema version 1, unique acceptance/gate IDs, bounded lists and closed
gate-to-acceptance references. The record must contain exactly one entry per
catalog gate with that gate's complete acceptance-ID set. Unused catalog fields
are not interpreted as qualification policy or validated as a full catalog.

Every qualification reference must bind the reconstructed subject and exact
local evidence bytes. A URL cannot identify conflicting evidence digests within
the record. Every upgrade `qualification_ref` must resolve to one of these bound
URLs. The shared `_Payloads` reader supplies safe file handling, byte/time limits
and changed-file checks; there is no download, new traversal engine or separate
trust path. `artifact_pass` and `not_applicable` require evidence references per
the canonical schema. `deployment_required` may leave its evidence list empty.
These are declarations retained from the record, not observed passing results.

Record and each catalog input are bounded at 1 MiB. The existing JSON limits
apply, with at most 5,000 acceptance IDs, 200 gates and 500 acceptance IDs per
gate. Qualification files use a separate instance of the existing evidence
reader budget described in [payload verification](release-artifacts.md).

The historical dictionary has exactly the digests selected by the authenticated
current manifest's `from_release_manifest_digest` and
`compatible_build_manifest_digests` fields. Each value contains exactly
`raw_manifest`, `detached_signature`, `public_key_pem` and `bundle_bytes`.
With no upgrade edges the dictionary must be empty. There is no retrieval,
recursive history traversal, supplied verified record or per-history trust
override. A shared historical digest is verified once, even when several
distinct edges refer to it. Current-manifest self-reference and duplicate
`(from_release_manifest_digest, from_data_version)` edge identities reject.

Before any verification subprocess, the helper bounds and detaches concrete
signature documents and the independently supplied trust policy. Raw manifests
and bundles are at most 1 MiB each; signature documents and public keys are at
most 16 KiB each; trust policy JSON is at most 1 MiB. At most 32 distinct
historical inputs and 16 MiB of their combined raw manifests, bundles, public
keys and canonical signature JSON are accepted. JSON is bounded before copying
to depth 32 and 100,000 visited nodes, including object keys. Custom containers,
byte subclasses, invalid Unicode and nonfinite or unsafe JSON numbers reject.

Every historical manifest goes through the original `verify_release_manifest`
using that same detached independent policy and pinned local Cosign. Original
raw-byte SHA-256 must equal its dictionary key; the current supported schema
applies without conversion. Explicitly trusted rotation keys are supported.
Signer names and timestamps do not establish trust, and successful verification
does not establish policy currency or authenticate the historical payloads.

Consumed data versions must be exact positive safe integers. Every edge's source
version must fit the authenticated predecessor interval, its target must fit the
current interval, and the edge must not decrease. Binary-only rollback requires
that the predecessor also supports the target. Every declared retained build
must support the target. These joins do not identify actually deployed builds.

The frozen result contains the preceding evidence observation, record/subject/
catalog digests, declared gate results, qualification digests, digest-sorted
`historical_manifests` verification observations and `upgrade_edge_bytes` in
current manifest order, including qualification references. Edge bytes use the
existing compatibility encoding. Scope is
`compatibility-record-reference-bytes-and-history-authentication`.
`predecessor_manifests_verified` is true only for a nonempty, completely
authenticated required set; empty observations remain false.
`evidence_authenticity_verified`, `compatibility_qualified` and
`qualified_for_runtime` remain false.

The helper does not establish upgrade eligibility, prove rollback safety or
check actual migration execution. Record presence or opaque qualification bytes do not prove
test outcomes, justified exclusions, current policy applicability or production
readiness. Private target qualification and activation remain separate. Callers
must preserve exact consumed bytes or reverify them before later use.

Tests compare shared rules with the independent design predicate, exercise stale
subjects/catalogs, altered record/evidence bytes, missing gates, unresolved
upgrade references and malformed encoding. Static oracle observation booleans
are confined to those test comparisons and never enter the runtime API. The
conditional native test signs current and historical original bytes with two
explicitly trusted keys using pinned Cosign, and checks wrong trust, digest and
signature. Protected temporary signing material is removed before verification.
The native qualification runner must deny network access to the whole test and
its subprocesses; Python socket blocking alone does not cover Cosign. Synthetic
qualification declarations remain unqualified. Unit tests separately cover
exact sets, one-hop sharing, version joins, immutable snapshots and bounds.

The existing `scripts/smoke-wheel.py` builds an sdist and then a wheel from that
sdist, installs the wheel into a separate environment, and imports both
`verify_release_evidence` and `verify_release_compatibility` outside the source
checkout. This checks installed packaging and import availability; it does not
execute qualification evidence or establish release or runtime readiness.
