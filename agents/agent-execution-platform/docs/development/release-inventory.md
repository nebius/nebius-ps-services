# Authenticated catalog and declared inventory closure

`ai_support.release_inventory.verify_release_inventory` first invokes the
canonical exact-byte manifest verifier with original manifest bytes, detached
signature metadata, independent trust policy/public key, local bundle and pinned
Cosign executable. It never accepts a caller-supplied verified record or success
flag as authentication.

The caller supplies exact local packaging-catalog, deployment-catalog and
configuration-schema bytes. Each SHA-256 must match its field in the authenticated
manifest. Catalog JSON retains the existing strict duplicate-key, Unicode, depth,
node-count and 1 MiB input limits. Configuration-schema bytes have a 2 MiB bound
and are authenticated without being executed or replacing the installed
`ContractRegistry` schema. The current full domain schema fits this bound.

The helper checks only the catalog projections needed for declared inventory:
unique family/workload/unit identities, closed workload references, baseline and
selected workload coverage, artifact-family kind/origin matching and exact names
for first-party and assembled artifacts, non-moving versions, artifact dependency
references and acyclic transitive
closure. Every declared artifact must reach the required build families from
the deployment catalog. Deployment unit coverage and exclusions must account for
the packaging workloads, and selected workloads must have deployment coverage.
This does not compile a deployment plan or validate every unused catalog field.

`ContractRegistry` remains the `ReleaseManifest`/`ReleaseArtifact` shape owner.
It enforces OCI versus blob transport/digest kinds, image platforms and required
chart archive digests. Inventory checks additionally enforce OCI chart repository
names and equality of an HTTPS chart's archive digest and blob digest. An OCI
chart's manifest and archive remain separate digest references; this helper
does not fetch, open or validate either payload.

The frozen result reports the authenticated manifest, three input digests and
sorted workload/artifact IDs. Its scope is `catalog-and-declared-inventory`.
`artifact_payloads_verified`, `evidence_verified` and `qualified_for_runtime`
are always `false`. No OCI index/child/config/layer, chart archive, artifact
signature, SBOM, license/provenance/vulnerability result, compatibility record or
qualification evidence bytes are consumed. Those checks remain required before
release acceptance, import or execution. This record is observation data, not an
activation token.

Tests compare shared closure criteria with the existing independent design
predicate in `tools/design-validation`, without adding that package to runtime
dependencies or treating its observation flags as authority. Unit seams are
explicitly limited to declared closure tests. With `AEP_COSIGN_EXECUTABLE` set,
the retained native composition case verifies the existing public signed fixture
against its original exact schema bytes. Substituting today's canonical schema
fails that original binding. A separate native case creates a fresh signature
binding the current canonical schema, removes its temporary private key before
product verification and rejects subsequent schema tampering. Both preserve the
distinction between authenticated declarations and artifact/evidence/runtime
qualification. Without the local pinned tool, native cases explicitly skip;
their skipped results do not establish cryptographic proof.
