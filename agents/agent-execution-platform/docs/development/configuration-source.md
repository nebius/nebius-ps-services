# Private configuration source compilation

`ai_support.configuration_source.compile_configuration_source` accepts exactly
two immutable `(name, bytes)` tuples inside a tuple: `application.yaml` and
`release.yaml`. Their order is irrelevant. The caller independently selects the
application directory and owns complete-tree selection and regular-file
provenance. The compiler performs no filesystem, Git or network retrieval of
these inputs. Broader private-layout fragments are unsupported and reject;
there is no merge, default, interpolation or silent omission.

Pass original `raw_manifest` bytes and independent expected repository-binding,
environment and deployment identities. `application.yaml` is the complete
existing `ConfigurationPayload`: `DeploymentProfile` without
`spec.configuration_digest` and `spec.release_manifest_digest`. The installed
schema owner derives its validator; either excluded field rejects. The compiler
also checks existing resource, budget and distributed-policy semantics. It
requires unique repository-binding IDs, one exact repository/environment match
and the independent deployment identity.

`release.yaml` contains only `release_manifest_digest`, a lowercase 64-character
SHA-256 matching the supplied manifest bytes. This equality authenticates neither
the manifest nor its pairing with configuration. Original signatures, independent
trust policies and the native verifier remain necessary.

## Source grammar and limits

Both files are strict UTF-8 without a BOM and contain one mapping document.
Block/flow collections, comments and quoted/block strings are supported. All
directives, explicit tags, anchors, aliases, merge keys and empty implicit scalars
reject. Mapping keys must resolve to strings; decoded duplicate keys reject.

Plain `true`, `false` and `null` use their lowercase JSON meanings. Numbers use
the JSON grammar, must be finite and must fit RFC 8785's integer domain. Other
nonempty plain values remain strings: `yes`, `on`, `012`, `0x10`, `.nan` and dates
are not implicitly converted. Quoting always preserves string type. Integer
schema positions reject fractional/exponent tokens and booleans even when their
numeric value could otherwise satisfy JSON Schema's integer type.

Application and manifest inputs are bounded to 1 MiB each; release selection to
16 KiB; canonical payload output to 1 MiB. Both streams receive a combined
100,000-event and 32-level collection-depth preflight before either complete
object graph is constructed. The compiler uses the pinned PyYAML parser with a
local scalar policy; the chart parser and global YAML constructors are unchanged.

The frozen result suppresses its representation and contains private canonical
payload bytes, payload/source/schema digests, the selected manifest digest and
`qualified_for_runtime=false`. Static error codes contain no supplied values.
Keep these private source and result bytes out of ordinary logs.

## Verification boundary

The native assembly tests compile actual YAML, sign a desired revision containing
the emitted payload's hash using a synthetic configuration key, and verify that
signature and an independently signed original release through the existing
assembly owner. They check exact payload preservation, exactly two inserted
digests and rejection of changed source, signatures and detached release choice.

```sh
AEP_COSIGN_EXECUTABLE=/absolute/path/to/pinned/cosign \
  uv run --locked pytest tests/unit/test_configuration_source.py \
  tests/unit/test_configuration_assembly.py
```

Without the explicit pinned executable, native tests skip and establish no native
signature evidence. Source compilation does not prove release-bound reference
closure, auxiliary catalogs, publisher/installer credential-reference traversal,
current binding immutability, Git review, import or activation. Scope identity
matching alone establishes none of those authorities. See
[configuration provenance](configuration-provenance.md) for original-input
verification and assembly boundaries.
