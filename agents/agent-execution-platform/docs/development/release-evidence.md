# Local evidence-reference and byte closure

`ai_support.release_evidence.verify_release_evidence` composes the actual
manifest, catalog/inventory and payload verifiers. It accepts their original
inputs plus a local evidence root and a mapping of bare SHA-256 digests to
relative file paths. A caller cannot substitute a verified record or success
flag for manifest authentication and payload verification.

After those checks, every artifact evidence reference must bind that artifact's
digest. Release-issued license and qualification references are mandatory for
every artifact. First-party and assembled artifacts additionally require
release-issued signature, SBOM, provenance and vulnerability references.
`upstream_signature` references must retain the `upstream` issuer label. At least
one license reference must match the artifact's `license_manifest_digest`.
These are the existing packaging predicate's metadata rules, not new trust
decisions inferred from a filename or report.

Every referenced evidence digest and the manifest's top-level `sbom_digest` must
resolve to exact local bytes. The existing `_Payloads` reader owns all file
opening, traversal and resource controls: regular non-executable files,
no followed symlinks, streaming SHA-256, before/after stability checks and bounded
paths/count/bytes/time. Evidence has a separate reader budget with the same
limits as [payload verification](release-artifacts.md). URLs are never fetched;
unused local entries are not verified. Repeated references to identical bytes
are counted separately while hashing their file once.

The frozen result reports the composed payload observation, consumed evidence
digests, total evidence bytes and reference count, including the release-level
SBOM reference. Its scope is `local-evidence-reference-bytes`. The manifest
signature authenticates its selection of these exact bytes. The evidence itself
remains opaque, and `evidence_authenticity_verified`, `qualification_verified`
and `qualified_for_runtime` are always `false`.

This helper does not verify individual artifact signatures, upstream signing
identities, report schemas, SBOM completeness, license compliance, vulnerability
policy, qualification conclusions or current policy applicability. The
compatibility record and its qualification evidence remain a separate boundary.
No configuration is imported or activated. The result is an observation of bytes
read; a consumer must retain those bytes or reverify them before use.

Focused tests compare metadata rejection with the independent existing design
predicate and exercise exact file substitution, missing evidence and safe-file
controls through the real shared reader. Unit-only manifest seams are labeled.
With `AEP_COSIGN_EXECUTABLE`, a native test signs a synthetic manifest using
protected temporary material, removes that material, then verifies the composed
manifest/payload/evidence path and rejects substituted evidence. Opaque fixture
reports intentionally remain unqualified; a successful digest check cannot
promote them to authentic signatures or passing qualification evidence.
