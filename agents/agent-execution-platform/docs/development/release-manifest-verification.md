# Exact-byte release manifest verification

`ai_support.release_manifest.verify_release_manifest` authenticates an original
UTF-8 `ReleaseManifest` using locally supplied detached `ReleaseSignature`
metadata, a Sigstore bundle, an independently supplied `ReleaseTrustPolicy` and
public PEM key. It has no network fetch, import, activation or artifact execution
interface. Callers must establish the provenance and currency of trust policy
and keys independently; a key downloaded beside an artifact is not trust.

The function checks existing contract schemas and strict JSON rules before using
the original manifest bytes. Whitespace changes and reserialization change the
authenticated subject. The manifest and descriptor signer must match. Key
fingerprints are SHA-256 of parsed DER SubjectPublicKeyInfo, rather than PEM
formatting. Removing a key or signer from the supplied current policy revokes
that choice. Non-public keys, malformed keys and ambiguous PEM documents fail.

The local profile uses Cosign **v3.1.6**, Sigstore bundle media type
`application/vnd.dev.sigstore.bundle.v0.3+json`, SHA-256 message subjects and
public-key verification. Only key-hint/message-signature bundles are accepted;
certificate, transparency-log and timestamp material are outside this profile.
The bundle hint must match the independently trusted key, and the actual
signature must still verify. The detached bundle digest is checked over its
exact supplied bytes; the URL is location metadata and is never fetched.

The exact official executable is selected by host platform:

| Host | SHA-256 |
| --- | --- |
| Darwin arm64 | `0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba` |
| Linux amd64 | `318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6` |

The verifier does not install or download tools. It copies the supplied local
executable into a private temporary directory while checking its digest, size
and source stability. Only that verified copy runs, with fixed local input paths,
a minimal environment, discarded output and a 30-second process bound. Timeout
or launch failure is an operational error, never a passing policy rejection.
Inputs and the executable snapshot are removed only after both the direct child
is reaped and its process group is absent. If bounded cleanup cannot establish
both conditions, the verifier reports an operational failure and retains private
directory custody and the actual process handle for the owning caller. The manifest
facade propagates that same pending-cleanup exception without replacing it with a
generic diagnostic; ordinary verifier errors retain their existing sanitized
messages. This preserves unresolved ownership and never establishes cleanup success.

Every verification entry point requires the operation's `threading.Event` as
`cancel_event`. Callers forward that same object through nested verification;
it is never part of signed inputs, retained records or their hashes. Checks
surround file copying, process launch and waits, archive traversal and return.
Async callers retain and join the verification thread when cancellation arrives.
Cancellation stops further work while preserving necessary cleanup and
conservative bookkeeping for an already submitted operation.

The fixed protected-key invocation uses `--insecure-ignore-tlog=true` intentionally:
this profile authenticates the public-key signature and makes no transparency or
trusted-timestamp claim. In the selected official source, key verification with
transparency disabled and no timestamps takes the offline key path, which skips
service-root discovery. No supplied URL or key URI reaches the process.

The immutable result retains original manifest bytes and source/tool digests.
`qualified_for_runtime` remains `false`. It does not verify artifact downloads,
SBOM contents, provenance, qualification evidence, catalog compatibility or any
referenced artifact signatures. It does not prove that a release is current or
authorized for a deployment. The result is observation data, not a serializable
authority token: import owners must invoke the verifier themselves.

`configuration.verify_role_artifact` uses this same verifier before opening an
instruction artifact. Its input is the original manifest bytes, detached
metadata, independent trust policy/key, local bundle and pinned executable.
There is no separate mapping-based or raw-RSA-signature interface. It retains
the local path, non-symlink, regular-file, non-executable, size and exact blob
digest checks and returns the authenticated manifest digest with the artifact
digest. This composes manifest authentication with one local blob check;
referenced evidence and runtime qualification remain separate.

Tests reuse checked-in public signature bytes as inputs and perform fresh real
verification; historical fixture outcomes are not inherited. Set
`AEP_COSIGN_EXECUTABLE` to the exact local binary to run all cases in
`tests/unit/test_release_manifest.py`. Without it, the four native cases
explicitly skip; structural and trust rejection tests still run. Native coverage
includes a stopped actual verifier child, timeout cleanup and independent
reaping verification. Local
Darwin verification was exercised under OS-level network denial. Linux execution
qualification remains separate from its published executable identity.

The role-artifact cases in `test_foundation_contract.py` label their mocked
verifier seam as unit-only file-consumer coverage. A separate native composed
case generates fresh protected temporary signing material, signs the original
manifest using the pinned Cosign tool, removes that material, then invokes the
real role-artifact consumer. It proves successful composition, changed-blob
rejection and removal of trust. Without `AEP_COSIGN_EXECUTABLE`, that native case
explicitly skips; the unit seam never substitutes for its cryptographic proof.

Sources checked for this implementation:

- [Official immutable Cosign v3.1.6 release](https://github.com/sigstore/cosign/releases/tag/v3.1.6)
- [Versioned blob-verification implementation](https://github.com/sigstore/cosign/blob/v3.1.6/cmd/cosign/cli/verify/verify_blob.go)
- [Versioned offline key and trust-material selection](https://github.com/sigstore/cosign/blob/v3.1.6/cmd/cosign/cli/verify/common.go)
- [Self-managed key support](https://docs.sigstore.dev/cosign/key_management/signing_with_self-managed_keys/)
