# Selected skill archive content and membership

`configuration_artifacts.verify_configuration_support_skill_archives` accepts
the same 26 explicit keyword arguments as the artifact-reference verifier plus
`raw_skill_bundle_bytes_by_artifact_id`. This separate map contains complete
compressed archive bytes keyed by their signed artifact IDs. The existing
model-artifact input keeps its current meaning.

The facade snapshots the concrete archive map and immutable registry bytes
before composing the artifact-reference verifier exactly once. It retains that
exact result and both original signature checks. Later mutations to caller maps
cannot replace the snapshots, retained manifest or retained instruction sources.
Registry and manifest hashes are rejoined before interpreting selected content.

## Signed archive identity

The supplied map must cover exactly the unique declared bundle IDs of selected
mandatory skills. Each resolves to a first-party HTTPS/blob manifest artifact
with kind `skill_bundle` and catalog family `skill_bundle:aep-skills`. SHA256 of
the complete supplied compressed bytes must equal its signed digest and every
referencing selected typed digest. This profile does not interpret an OCI
manifest digest as a compressed-byte digest.

Multiple skills sharing one artifact ID use one inspection and budget charge.
Different signed IDs remain distinct observations and charges even if their
bytes are identical. Individual instruction carriers retain their independent
identities. Empty and core-only selections require an empty archive map and add
no archive parsing or support-resource reads.

## Complete selected files

Each selected skill owns `skills/<skill_id>/`. Its canonical declared file paths
must remain strictly inside that prefix and include the exact entrypoint. The
set must equal every regular archive member under that namespace: missing or
extra files fail, and directories cannot substitute for files. Every member's
recomputed SHA256 must match its declaration. The entrypoint also matches the
retained authenticated instruction bytes directly, including their hashes.

Shared bundles may contain other skills and unrelated members. Their full
archive structure and resource usage are inspected, while their file
declarations and content remain unqualified. Selected namespaces are disjoint;
conflicting claims fail. The verifier always consumes the complete archive.

## Explicit gzip and USTAR profile

Only one complete gzip stream containing strict POSIX USTAR is supported. There
is no ZIP fallback, filesystem extraction, recursive inspection or execution.
The bounded decoder rejects incomplete or corrupt streams, concatenated streams
and suffixes. A physical-header pass validates checksums, USTAR magic/version,
ordinary octal fields, type flags and complete padded extents before the existing
TAR reader processes logical members. Both views must agree.

Regular-file and directory headers are allowed. PAX/GNU extensions, base-256
numbers, links, special devices, FIFOs and sparse entries fail. Directories have
zero payload size. File padding is zero. At least two zero terminator blocks
and aligned zero-only remaining padding are required; later nonzero data fails.

Raw name/prefix fields use canonical relative ASCII paths and contain no hidden
data after NUL padding. An empty prefix is valid; otherwise it joins the name
with exactly one slash. Reject absolute paths, empty/dot/parent components,
backslashes, colons, percent escapes, duplicate effective paths and file/ancestor
conflicts. Only a directory may have one final slash. USTAR's 100-byte name and
155-byte prefix fields intentionally support fewer paths than the broader
registry schema.

Regular files reject executable mode bits, and all entries reject privilege or
special mode bits outside 0777. Opaque content is hashed without executing or
classifying it. A non-executable file mode alone does not establish curated
instruction eligibility; this verifier supplies structural and content evidence.

## Fixed bounds and result

The profile preserves the prior registry, manifest, role, skill and instruction
source bounds. Its additional limits are:

- At most 64 archive-map entries, 4 MiB per compressed value and 8 MiB aggregate.
- One shared 16 MiB accounting budget, charged for compressed bytes, expanded
  TAR bytes and member contents across unique artifact IDs.
- At most 4,096 members and eight effective path components, including `skills`
  and the skill ID. No member archive is recursively inspected.
- At most 1 MiB per regular file, enforced before logical content reads.
- Between one and 500 unique declared files per selected skill.

Physical preflight does not double-charge the logical reader's member count.
Cancellation is checked around composition and decompression and through bounded
loops. New errors use static `configuration_support_skill_archives_` reason
codes without supplied content. The added owner opens no files or resources,
makes no network requests and executes no content; prior owners preserve their
existing verification behavior.

The result retains the previous verifier object, deterministic per-skill
file/hash/size observations, per-bundle counts and sizes, selected support roles,
explicit unchecked core roles, input hashes and budget counts. Every record is
frozen and slotted, suppresses its representation and fixes
`qualified_for_runtime` to `False` without a constructor override.

This proves selected-skill membership and declared file content. Curated content
eligibility, individual version semantics, compiled roles, core ceilings, current
grants, task-root eligibility, mandatory loading and activation remain separate.
It does not qualify all unselected content in a shared bundle.

The subsequent [curated mandatory-file check](configuration-support-skill-content.md)
joins these observations to exact reviewed packaged instruction sources. That
separate supported profile does not change this verifier's opaque-file behavior.

The profile accounts for the standard library's automatic TAR-format detection
and explicit decoder state described in the official
[Python TAR documentation](https://docs.python.org/3.13/library/tarfile.html)
and [zlib documentation](https://docs.python.org/3.13/library/zlib.html).
