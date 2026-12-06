# Local release payload verification

`ai_support.release_artifacts.verify_release_artifacts` composes the canonical
manifest signature and catalog/inventory verifiers. Callers provide the same
original manifest, detached metadata, independent trust policy/public key,
verification bundle, pinned local Cosign executable and exact catalog/schema
bytes. An authenticated record or caller-controlled success flag cannot replace
those inputs.

The additional inputs are one local artifact root and a mapping of bare SHA-256
digests to relative file paths. Every signed inventory artifact must be supplied,
including declared build dependencies. The verifier opens directories and files
without following symlinks, accepts regular non-executable files, hashes in
bounded chunks and checks file size and timestamps before and after reading.
Missing, changed or substituted files reject. Descriptor URLs and embedded data
never cause retrieval or replace local files. Unreferenced supplied paths are
not verified and do not appear in the result.

For blob artifacts, SHA-256 covers the exact file. OCI artifacts retain the exact
manifest or index bytes, every retained index child, each manifest configuration
and every layer. Each descriptor's SHA-256 and byte length must agree with its
local object. OCI and Docker distribution v2 manifest/index media types share
the supported descriptor traversal. Unknown manifest types and non-SHA-256
descriptors reject as unsupported. Unknown configuration or layer types remain
opaque bytes; they cannot supply the selected image or chart metadata.

Image configuration metadata must supply `os` and `architecture`. Any index
platform declaration must agree with its referenced image configurations. The
first `linux/amd64` leaf in index order is recorded for each image artifact;
a direct image manifest is also supported. This records byte and declared
platform identity as an inventory observation; it does not select a runtime
platform or CPU variant, or prove native execution. Optional CPU variants,
OS features and other runtime constraints remain deployment qualification work.

For OCI charts, the Helm configuration name/version must match the signed
artifact, and exactly one Helm chart content layer must match `archive_digest`.
Other retained layers are also hashed. For HTTPS charts, inventory validation
already requires `archive_digest` to equal the blob digest. This step hashes the
archive without unpacking or parsing it. A manifest's optional `subject` is a
weak association, not a payload dependency; it does not substitute for separately
required evidence verification.

Bounds are 2,048 supplied objects, 4,096 characters per relative path,
4 GiB per file, 16 GiB total distinct payload
bytes, 1 MiB per parsed JSON object, 16 MiB total parsed metadata, 16 nested index
levels, 500 descriptors per index/manifest and 8,192 traversal visits. A 120-second
monotonic deadline bounds the local verification loop. The existing strict JSON
parser rejects duplicate keys, invalid Unicode, nonfinite numbers and excessive
structure. These are local verifier limits, not deployment performance criteria.

The frozen result contains authenticated inventory, consumed payload digests,
selected image manifest digests and the total hashed payload bytes. Its scope is
`local-payload-descriptor-closure`. It is an observation of bytes read, not a
lease on mutable paths: a consumer must retain those exact bytes or reverify
before use. `evidence_verified`, `archive_contents_verified` and
`qualified_for_runtime` remain `false`.

No artifact signatures, SBOM/license/provenance/vulnerability/compatibility or
qualification evidence are verified here. No archive is extracted, layer is
decompressed, uncompressed DiffID is checked, filesystem is applied, chart is
rendered, artifact is executed, configuration is imported or deployment is
activated. Those obligations remain separate before release acceptance or use.

The tests use an explicitly labeled unit-only authentication seam for payload
mutations. The conditional native test creates protected ephemeral signing
material, signs exact synthetic fixture bytes with pinned Cosign, removes that
material, then exercises actual signature, inventory and payload composition.
`AEP_COSIGN_EXECUTABLE` enables that test; absence explicitly skips it. Synthetic
opaque layer/archive bytes prove digest checks only, never archive validity.

Protocol references:

- [OCI 1.1.1 descriptors](https://github.com/opencontainers/image-spec/blob/v1.1.1/descriptor.md)
  define size and digest binding.
- [OCI manifests](https://github.com/opencontainers/image-spec/blob/v1.1.1/manifest.md),
  [indexes](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)
  and [configuration](https://github.com/opencontainers/image-spec/blob/v1.1.1/config.md)
  define content references and declared platform identity.
- [OCI media types](https://github.com/opencontainers/image-spec/blob/v1.1.1/media-types.md)
  describe the corresponding Docker formats.
- [Helm registry format](https://helm.sh/docs/topics/registries/#helm-chart-manifest)
  defines the chart configuration, content and provenance layers.
